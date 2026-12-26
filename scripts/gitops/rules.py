"""What the installation of Argo CD must fulfil (SHOP-087, ADR-0027). Static: no cluster. Each function returns its
findings as text. The expected values are written by hand and not derived from the manifests."""

from __future__ import annotations

from typing import Any

from chart_checks.render import Document, pins

from .rules_apps import application_problems, project_problems

OWN = "eshop-local/"
WORKLOADS = {"argocd-application-controller": 1, "argocd-repo-server": 1, "argocd-redis": 1, "argocd-server": 0}
KINDS = {"Namespace", "CustomResourceDefinition", "ServiceAccount", "Role", "RoleBinding", "ConfigMap", "Secret",
         "Service", "Deployment", "StatefulSet", "NetworkPolicy"}  # fmt: skip
READ, WRITE = {"get", "list", "watch"}, {"create", "update", "patch"}
# Kind -> what Argo CD may do with it in the namespace of the application. No Secrets, no `delete` for data.
DEPLOY = {
    "configmaps": READ | WRITE | {"delete"}, "services": READ | WRITE | {"delete"},
    "deployments": READ | WRITE | {"delete"}, "jobs": READ | WRITE | {"delete"},
    "networkpolicies": READ | WRITE | {"delete"}, "persistentvolumeclaims": READ | WRITE,
    "statefulsets": READ | WRITE, "pods": READ, "replicasets": READ,
}  # fmt: skip
VIEW = {kind: {"get"} for kind in DEPLOY} | {"events": {"list"}}
SETTINGS = {
    "argocd-cm": {"users.anonymous.enabled": "false", "accounts.admin": "login", "exec.enabled": "false",
                  "kustomize.enable": "false", "jsonnet.enable": "false", "statusbadge.enabled": "false"},
    "argocd-rbac-cm": {"policy.default": ""},
}  # fmt: skip
CLUSTER = {"name": "in-cluster", "server": "https://kubernetes.default.svc", "namespaces": "eshop", "config": "{}"}
CONTROLLER, REPO, REDIS, SERVER = WORKLOADS
PRIVATE = ["10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"]
# Policy -> (pods it applies to, direction, who or where, ports). Anything else is refused.
Peers = list[tuple[Any, tuple[int, ...]]]
POLICIES: dict[str, tuple[set[str], str, Peers]] = {
    "default-deny": (set(), "Ingress, Egress", []),
    "all-to-dns": (set(), "Egress", [("dns", (53, 53))]),
    "redis-in": ({REDIS}, "Ingress", [({CONTROLLER, REPO, SERVER}, (6379,))]),
    "repo-server-in": ({REPO}, "Ingress", [({CONTROLLER, SERVER}, (8081,))]),
    "controller-and-server-out": ({CONTROLLER, SERVER}, "Egress", [
        ({REDIS}, (6379,)), ({REPO}, (8081,)), (["10.244.0.0/16"], (6443,))]),
    "repo-server-out": ({REPO}, "Egress", [({REDIS}, (6379,)), (PRIVATE, (443,))]),
}  # fmt: skip


def selected(selector: dict[str, Any]) -> set[str]:
    names = set()
    if label := selector.get("matchLabels", {}).get("app.kubernetes.io/name"):
        names.add(label)
    for expression in selector.get("matchExpressions", []):
        names |= set(expression["values"]) if expression["operator"] == "In" else {"?"}
    return names


def peer(item: dict[str, Any]) -> Any:
    if item.keys() == {"podSelector"}:
        return selected(item["podSelector"]) or "every pod"
    if item.keys() == {"ipBlock"} and item["ipBlock"].get("cidr") == "0.0.0.0/0":
        return item["ipBlock"].get("except", [])
    dns = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
           "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}  # fmt: skip
    return "dns" if item == dns else "?"


def policy_problems(documents: list[Document]) -> list[str]:
    found = {}
    for policy in (d for d in documents if d["kind"] == "NetworkPolicy"):
        spec = policy["spec"]
        rules = [("from", r) for r in spec.get("ingress", [])] + [("to", r) for r in spec.get("egress", [])]
        peers = [(peer(r[side][0]) if len(r.get(side, [])) == 1 else "?", tuple(p["port"] for p in r.get("ports", [])))
                 for side, r in rules]  # fmt: skip
        found[policy["metadata"]["name"]] = (selected(spec["podSelector"]), ", ".join(spec["policyTypes"]), peers)
    return [f"network policy {name}: not the agreed one" for name in sorted(found.keys() | POLICIES.keys())
            if found.get(name) != POLICIES.get(name)]  # fmt: skip


def rights(role: Document) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for rule in role["rules"]:
        for resource in rule.get("resources", ["?"]):
            found.setdefault(resource, set()).update(rule["verbs"])
    return found


def access_problems(documents: list[Document]) -> list[str]:
    roles = {(d["metadata"]["namespace"], d["metadata"]["name"]): d for d in documents if d["kind"] == "Role"}
    expected = {("eshop", "argocd-deploy"), ("eshop", "argocd-view"), ("argocd", CONTROLLER), ("argocd", SERVER)}
    problems = [] if roles.keys() == expected else ["roles: more or fewer than agreed"]
    for name, wanted in (("argocd-deploy", DEPLOY), ("argocd-view", VIEW)):
        if ("eshop", name) in roles and rights(roles["eshop", name]) != wanted:
            problems.append(f"{name}: other rights in the application's namespace than agreed")
    for rule in roles.get(("argocd", SERVER), {}).get("rules", []):
        writes = set(rule["verbs"]) - READ
        if "delete" in writes or ("applications" in rule["resources"] and "create" in writes):
            problems.append(f"{SERVER}: could create or delete Applications or settings")
    return problems


def pod_problems(workload: Document) -> list[str]:
    name, pod = workload["metadata"]["name"], workload["spec"]["template"]["spec"]
    pin = pins()
    images = {f"{OWN}{pin[key].split('@')[0]}" for key in ("ARGOCD_IMAGE", "REDIS_IMAGE")}
    problems = [] if workload["spec"].get("replicas", 1) == WORKLOADS.get(name) else [f"{name}: other number of pods"]
    if any(pod.get(key) for key in ("hostNetwork", "hostPID", "hostIPC")) or any("hostPath" in v for v in pod["volumes"]):
        problems.append(f"{name}: uses the host")
    for container in pod["containers"] + pod.get("initContainers", []):
        security = pod.get("securityContext", {}) | container.get("securityContext", {})
        limits = container.get("resources", {})
        checks = {
            "image is not a pinned one": container["image"] in images,
            "image could be pulled": container.get("imagePullPolicy") == "Never",
            "is not locked down": (security.get("allowPrivilegeEscalation"), security.get("readOnlyRootFilesystem"),
                                   security.get("capabilities")) == (False, True, {"drop": ["ALL"]}),
            "may run as root": security.get("runAsNonRoot") is True,
            "no seccomp": security.get("seccompProfile") == {"type": "RuntimeDefault"},
            "requests or limits are missing": all({"cpu", "memory"} <= limits.get(k, {}).keys() for k in ("requests", "limits")),
        }  # fmt: skip
        problems += [f"{name}: {text}" for text, passed in checks.items() if not passed]
    return problems


def install_problems(documents: list[Document]) -> list[str]:
    problems = [f"kind {d['kind']} is not allowed" for d in documents if d["kind"] not in KINDS]
    workloads = [d for d in documents if d["kind"] in ("Deployment", "StatefulSet")]
    if sorted(d["metadata"]["name"] for d in workloads) != sorted(WORKLOADS):
        problems.append("components: more or fewer than agreed")
    for workload in workloads:
        problems += pod_problems(workload)
    for document in documents:
        name, kind = document["metadata"]["name"], document["kind"]
        if kind == "Service" and document["spec"].get("type", "ClusterIP") != "ClusterIP":
            problems.append(f"{name}: Service is open to the outside")
        if kind == "Secret":
            content = document.get("data", {}) | document.get("stringData", {})
            if content != {"in-cluster": CLUSTER, "argocd-secret": {}}.get(name):
                problems.append(f"{name}: a Secret with content in Git")
        if kind == "ConfigMap":
            data = document.get("data", {})
            problems += [f"{name}: {key} is not '{value}'" for key, value in SETTINGS.get(name, {}).items()
                         if data.get(key) != value]  # fmt: skip
        if kind == "Namespace" and document["metadata"]["labels"].get("pod-security.kubernetes.io/enforce") != "restricted":
            problems.append(f"{name}: the namespace does not refuse unsafe pods")
    return problems + access_problems(documents) + policy_problems(documents)


def problems(installation: list[Document], projects: list[Document], applications: list[Document]) -> list[str]:
    return install_problems(installation) + project_problems(projects) + application_problems(applications)
