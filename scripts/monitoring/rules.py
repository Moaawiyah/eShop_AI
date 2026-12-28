"""What the manifests of the monitoring must fulfil (SHOP-089, ADR-0028). Static: no cluster. Each function returns its
findings as text. The expected values are written by hand and not derived from the manifests."""

from __future__ import annotations

from typing import Any

from chart_checks.render import Document, pins
from chart_checks.rules import COMPONENT, LOCKED, looks_secret

from . import network

# Workload -> pinned image, user, highest memory request and limit in MiB. The sum of the limits of the first four is the
# most that the monitoring can take; the rest is off by default.
WORKLOADS = {"prometheus": ("PROMETHEUS_IMAGE", 65534, 128, 320), "alertmanager": ("ALERTMANAGER_IMAGE", 65534, 32, 96),
             "kube-state-metrics": ("KUBE_STATE_METRICS_IMAGE", 65534, 32, 96), "grafana": ("GRAFANA_IMAGE", 472, 128, 320)}  # fmt: skip
TRACING = {"otel-collector": ("OTEL_COLLECTOR_IMAGE", 10001, 48, 128), "jaeger": ("JAEGER_IMAGE", 10001, 64, 256)}
KINDS = {"ConfigMap", "Deployment", "Namespace", "NetworkPolicy", "Role", "RoleBinding", "Service", "ServiceAccount"}
READ = [{"apiGroups": [""], "resources": ["pods"], "verbs": ["list", "watch"]},
        {"apiGroups": ["apps"], "resources": ["deployments", "statefulsets"], "verbs": ["list", "watch"]}]  # fmt: skip
READER = "kube-state-metrics"
WHERE = {"eshop", "monitoring"}
POD_SETTINGS = {"containers", "volumes", "securityContext", "enableServiceLinks", "automountServiceAccountToken",
                "terminationGracePeriodSeconds", "serviceAccountName"}  # fmt: skip
STRICT = {"pod-security.kubernetes.io/enforce": "restricted"}


def access_problems(documents: list[Document]) -> list[str]:
    """Exactly one account with exactly these rights, and only its pod gets a token."""
    problems = []
    roles = {d["metadata"]["namespace"]: d for d in documents if d["kind"] == "Role"}
    bindings = {d["metadata"]["namespace"]: d for d in documents if d["kind"] == "RoleBinding"}
    if len([d for d in documents if d["kind"] in ("Role", "RoleBinding")]) != 4 or roles.keys() != WHERE or bindings.keys() != WHERE:
        problems.append("rights: more or fewer roles than agreed")
    problems += [f"rights in {where}: not the agreed ones" for where, role in roles.items() if role["rules"] != READ]
    subject = {"kind": "ServiceAccount", "name": READER, "namespace": "monitoring"}
    reference = {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": READER}
    problems += [f"rights in {where}: given to somebody else" for where, binding in bindings.items()
                 if (binding["subjects"], binding["roleRef"]) != ([subject], reference)]  # fmt: skip
    accounts = [(d["metadata"]["name"], d.get("automountServiceAccountToken")) for d in documents if d["kind"] == "ServiceAccount"]
    return problems + ([] if accounts == [(READER, False)] else ["accounts: not the agreed one"])


def mebibytes(value: str) -> int:
    return int(value.removesuffix("Mi")) if value.endswith("Mi") else 10**6


def pod_problems(name: str, workload: Document, plan: tuple[str, int, int, int]) -> list[str]:
    key, user, request, limit = plan
    pod = workload["spec"]["template"]["spec"]
    security, token = pod.get("securityContext", {}), name == READER
    checks = {
        "more or fewer than one pod": workload["spec"].get("replicas") == 1,
        "service links are on": pod.get("enableServiceLinks") is False,
        "gets a Kubernetes token": (pod.get("automountServiceAccountToken"), pod.get("serviceAccountName", "")) == (token, READER if token else ""),
        "wrong user": (security.get("runAsNonRoot"), security.get("runAsUser"), security.get("runAsGroup")) == (True, user, user),
        "no RuntimeDefault seccomp": security.get("seccompProfile") == {"type": "RuntimeDefault"},
        "pod setting is not allowed": pod.keys() <= POD_SETTINGS and len(pod["containers"]) == 1,
        "volume type not allowed": all(v.keys() - {"name"} <= {"emptyDir", "configMap"} for v in pod.get("volumes", [])),
        "emptyDir without a size limit": all("sizeLimit" in v["emptyDir"] for v in pod.get("volumes", []) if "emptyDir" in v),
    }  # fmt: skip
    container = pod["containers"][0]
    resources = container.get("resources", {})
    held = [source["secretRef"]["name"] for source in container.get("envFrom", []) if "secretRef" in source]
    memory = [mebibytes(resources.get(part, {}).get("memory", "")) for part in ("requests", "limits")]
    checks |= {
        "image is not the pinned one": container["image"] == f"eshop-local/{pins()[key].split('@')[0]}",
        "image could be pulled": container.get("imagePullPolicy") == "Never",
        "container is not locked down": container.get("securityContext") == LOCKED,
        "no CPU request or limit": all("cpu" in resources.get(part, {}) for part in ("requests", "limits")),
        "more memory than planned": memory[0] <= request and memory[1] <= limit,
        "a probe is missing": {"readinessProbe", "livenessProbe"} <= container.keys(),
        "port of the host": not any("hostPort" in port for port in container.get("ports", [])),
        "holds other Secrets than its own": held == (["grafana-secrets"] if name == "grafana" else []),
        "secret written into the manifest": not any("valueFrom" in e or looks_secret(e["name"], e.get("value", "")) for e in container.get("env", [])),
        "may change its settings": not any("web.enable" in argument for argument in container.get("args", [])),
    }  # fmt: skip
    return [f"{name}: {text}" for text, passed in checks.items() if not passed]


def retention_problems(documents: list[Document]) -> list[str]:
    arguments = named(documents, "prometheus").get("args", [])
    wanted = {"--storage.tsdb.retention.time=24h", "--storage.tsdb.retention.size=512MB"}
    found = [] if wanted <= set(arguments) else ["prometheus: does not forget after 24 hours or 512 MB"]
    origins = [argument for argument in arguments if argument.startswith("--web.cors")]
    return found + ([] if origins == [r"--web.cors.origin=http://127\.0\.0\.1:9090"] else ["prometheus: other web pages may read it"])


def named(documents: list[Document], workload: str) -> dict[str, Any]:
    """The container of a workload."""
    found = next(d for d in documents if d["kind"] == "Deployment" and d["metadata"]["name"] == workload)
    container: dict[str, Any] = found["spec"]["template"]["spec"]["containers"][0]
    return container


def problems(documents: list[Document], *, tracing: bool = False) -> list[str]:
    found = [f"kind {d['kind']} is not allowed" for d in documents if d["kind"] not in KINDS]
    planned = TRACING if tracing else WORKLOADS
    workloads = {d["spec"]["template"]["metadata"]["labels"].get(COMPONENT, "?"): d for d in documents if d["kind"] == "Deployment"}
    if workloads.keys() != planned.keys():
        found.append("components: more or fewer than agreed")
    for name, workload in workloads.items():
        found += pod_problems(name, workload, planned.get(name, ("PROMETHEUS_IMAGE", -1, 0, 0)))
    for document in documents:
        name, kind = document["metadata"]["name"], document["kind"]
        where = document["metadata"].get("namespace", "monitoring" if kind == "Namespace" else "")
        if where != "monitoring" and not (kind in ("Role", "RoleBinding") and where in WHERE):
            found.append(f"{kind} {name}: in another namespace")
        if kind == "Service" and document["spec"].get("type", "ClusterIP") != "ClusterIP":
            found.append(f"{name}: Service is open to the outside")
        if kind == "Namespace" and not STRICT.items() <= document["metadata"]["labels"].items():
            found.append(f"{name}: the namespace does not refuse unsafe pods")
    if not tracing:
        found += access_problems(documents) + (retention_problems(documents) if "prometheus" in workloads else [])
    return found + network.differences(documents, tracing=tracing)
