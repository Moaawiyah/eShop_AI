"""Who else has the rights of Argo CD? Another binding for one of its accounts, or another pod that uses them. Reads only."""

from __future__ import annotations

import json
from typing import Any

from cluster_proofs.core import Target

from .applications import NAMESPACE

COMPARED = {NAMESPACE, "eshop"}  # own.py compares every RoleBinding there
STARTS_PODS = "pods,replicationcontrollers,replicasets.apps,daemonsets.apps,jobs.batch,cronjobs.batch"
EVERYBODY = {"system:serviceaccounts", "system:authenticated"}
# What Kubernetes gives everybody: which kinds exist, and who I am.
HARMLESS = {"system:basic-user", "system:discovery", "system:public-info-viewer", "system:service-account-issuer-discovery"}


def means_argocd(subject: dict[str, Any]) -> bool:
    name = subject["name"]
    if subject["kind"] == "ServiceAccount":
        return bool(subject.get("namespace") == NAMESPACE)
    return name in EVERYBODY | {f"system:serviceaccounts:{NAMESPACE}"} or name.startswith(f"system:serviceaccount:{NAMESPACE}:")


def binding_problems(target: Target) -> list[str]:
    text = target.kubectl("get", "clusterrolebindings,rolebindings", "--all-namespaces", "-o", "json").stdout
    found = []
    for item in json.loads(text)["items"]:
        space, name = item["metadata"].get("namespace", ""), item["metadata"]["name"]
        same = (item["roleRef"]["kind"], item["roleRef"]["name"]) == ("ClusterRole", name)
        if space in COMPARED or (not space and same and name in HARMLESS):
            continue
        if any(means_argocd(subject) for subject in item.get("subjects") or []):
            where = f"RoleBinding/{name} in {space}" if space else f"ClusterRoleBinding/{name}"
            found.append(f"{where}: gives Argo CD more rights ({item['roleRef']['name']})")
    return sorted(found)


def pod_problems(target: Target, known: set[str], space: str) -> list[str]:
    """Everything in the namespace that is a pod or starts pods belongs to a workload in Git. `known`: their kinds and names."""
    items = json.loads(target.kubectl("-n", space, "get", STARTS_PODS, "-o", "json").stdout)["items"]
    owners = {}
    for item in items:
        [owner] = [o for o in item["metadata"].get("ownerReferences", []) if o.get("controller")] or [{"kind": "", "name": ""}]
        owners[f"{item['kind']}/{item['metadata']['name']}"] = f"{owner['kind']}/{owner['name']}"
    fine = known | {name for name, owner in owners.items() if name.startswith("ReplicaSet/") and owner in known}
    found = [f"{name} in {space}: does not belong to a workload in Git" for name, owner in sorted(owners.items())
             if name not in fine and owner not in fine]  # fmt: skip
    # The only containers that a running pod can get; its workload does not show them.
    return found + [f"{item['kind']}/{item['metadata']['name']} in {space}: somebody added a debug container; delete the pod"
                    for item in items if item.get("spec", {}).get("ephemeralContainers")]  # fmt: skip
