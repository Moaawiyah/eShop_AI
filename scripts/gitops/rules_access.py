"""Every right of Argo CD, written by hand (SHOP-087, docs/SECURITY.md 16.1). The comparison is exact: one more verb, kind,
name, namespace, account or role is refused. This matters most for access.yaml, because the exception for Trivy's
KSV-0056 would also cover a wider rule that somebody adds to that file later."""

from __future__ import annotations

from typing import Any

from chart_checks.render import Document

Right = tuple[str, str, str, str]  # API group, resource, verb, name of the object ("" = any)
READ = "get list watch"
APPLY = f"{READ} create patch"
CONTROLLER, SERVER = "argocd-application-controller", "argocd-server"
RBAC = {"Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"}


def rights(*rules: tuple[str, str, str]) -> set[Right]:
    return {
        (group, resource, verb, "")
        for group, resources, verbs in rules
        for resource in resources.split()
        for verb in verbs.split()
    }


NETWORK = "networking.k8s.io"
SETTINGS = {
    ("", "secrets", verb, name) for verb in ("update", "patch") for name in ("argocd-secret", "argocd-initial-admin-secret")
}
ROLES: dict[tuple[str, str], set[Right]] = {
    ("eshop", "argocd-deploy"): rights(
        ("", "configmaps persistentvolumeclaims", APPLY), ("apps", "statefulsets", APPLY), ("apps", "deployments", f"{APPLY} delete"),
        ("batch", "jobs", f"{APPLY} update delete"), ("", "pods", READ), ("apps", "replicasets", READ)),
    ("eshop", "argocd-network-policies"): rights((NETWORK, "networkpolicies", f"{APPLY} delete")),
    ("eshop", "argocd-services"): rights(("", "services", APPLY)),
    ("eshop", "argocd-view"): rights(
        ("", "configmaps services persistentvolumeclaims pods", "get"), ("apps", "deployments replicasets statefulsets", "get"),
        ("batch", "jobs", "get"), (NETWORK, "networkpolicies", "get"), ("", "events", "list")),
    # In its own namespace. The Secrets there are Argo CD's own: password hash, signing key, the entry for this cluster.
    ("argocd", CONTROLLER): rights(
        ("", "configmaps secrets", READ), ("argoproj.io", "applications", f"{READ} update patch"),
        ("argoproj.io", "appprojects", READ), ("", "events", "create")),
    ("argocd", SERVER): SETTINGS | rights(
        ("", "configmaps secrets", READ), ("", "secrets", "create"), ("argoproj.io", "applications", f"{READ} update patch"),
        ("argoproj.io", "appprojects applicationsets", READ), ("", "events", "create list")),
}  # fmt: skip
# Role -> the only account that has it. Bindings have the name of their role.
ACCOUNTS = {key: SERVER if key[1] in ("argocd-view", SERVER) else CONTROLLER for key in ROLES}


def granted(role: Document) -> set[Right]:
    found = set()
    for rule in role.get("rules") or []:
        if rule.keys() - {"apiGroups", "resources", "verbs", "resourceNames"}:
            found.add(("?", "?", "?", "?"))
        found |= {(group, resource, verb, name) for group in rule.get("apiGroups", ["?"]) for resource in rule.get("resources", ["?"])
                  for verb in rule["verbs"] for name in rule.get("resourceNames") or [""]}  # fmt: skip
    return found


def binding(key: tuple[str, str]) -> dict[str, Any]:
    return {"roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": key[1]},
            "subjects": [{"kind": "ServiceAccount", "name": ACCOUNTS[key], "namespace": "argocd"}]}  # fmt: skip


def access_problems(documents: list[Document]) -> list[str]:
    problems = []
    seen: dict[str, list[tuple[str, str]]] = {kind: [] for kind in RBAC}
    for document in (d for d in documents if d["kind"] in RBAC):
        kind, key = document["kind"], (document["metadata"].get("namespace", ""), document["metadata"]["name"])
        seen[kind].append(key)
        if kind == "Role" and key in ROLES and (difference := granted(document) ^ ROLES[key]):
            texts = sorted(" ".join(part for part in right if part) for right in difference)
            problems.append(f"{key[1]}: other rights than agreed: {', '.join(texts)}")
        if kind == "RoleBinding" and key in ROLES and {k: document.get(k) for k in ("roleRef", "subjects")} != binding(key):
            problems.append(f"{key[1]}: bound to another role or account than agreed")
    for kind in sorted(RBAC):
        if sorted(seen[kind]) != (sorted(ROLES) if kind.startswith("Role") else []):
            problems.append(f"{kind}: more or fewer than agreed")
    return problems
