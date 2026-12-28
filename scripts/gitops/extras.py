"""Objects in the namespace of the shop that are neither in Git nor expected. Only their names are read: some are Secrets."""

from __future__ import annotations

from cluster_proofs.core import Target
from cluster_secrets import GROUPS, HOLDERS

from .contents import Object

# deployed.py compares the content of workloads, Services, network policies and ConfigMaps, foreign.py the pods, own.py roles and bindings.
KINDS = ("configmaps", "secrets", "serviceaccounts", "persistentvolumeclaims", "resourcequotas", "limitranges", "ingresses.networking.k8s.io",
         "poddisruptionbudgets.policy", "horizontalpodautoscalers.autoscaling")  # fmt: skip
# Everything that is right although no chart of the shop contains it. A new component adds its objects here.
EXPECTED = {
    "configmap/kube-root-ca.crt", "serviceaccount/default",  # Kubernetes itself, in every namespace
    *(f"secret/{name}" for name in HOLDERS),  # `cluster.sh secrets`
    *(f"configmap/unfinished-rotation-{group}" for group in GROUPS),  # the same, after a stopped rotation
}  # fmt: skip


def in_git(items: list[Object]) -> set[str]:
    """Their names as `kubectl get -o name` writes them, and the volumes that a StatefulSet orders."""
    names = {f"{item['kind'].lower()}/{item['metadata']['name']}" for item in items}
    for item in (item for item in items if item["kind"] == "StatefulSet"):
        names |= {f"persistentvolumeclaim/{volume['metadata']['name']}-{item['metadata']['name']}-{number}"
                  for volume in item["spec"].get("volumeClaimTemplates", []) for number in range(item["spec"].get("replicas", 1))}  # fmt: skip
    return names


def extra_problems(target: Target, items: list[Object], space: str) -> list[str]:
    names = target.kubectl("-n", space, "get", ",".join(KINDS), "-o", "name").stdout.split()
    short = {f"{kind.split('.')[0]}/{name}" for kind, name in (line.split("/", 1) for line in names)}
    return [f"{name} in {space}: unknown to Git" for name in sorted(short - in_git(items) - EXPECTED)]
