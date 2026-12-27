"""Does Argo CD itself run as it is in Git: its settings, rights, programs, network rules and projects? It does not manage
these objects, so nothing else would notice a change by hand. Reads only."""

from __future__ import annotations

import json
from typing import Any

from cluster_proofs.core import Target

from . import install, render
from .applications import FOLDER, NAMESPACE
from .rules_access import NETWORK
from .source import REPOSITORY, Source

Object = dict[str, Any]
KINDS = {"ConfigMap": "configmaps", "Role": "roles", "RoleBinding": "rolebindings", "NetworkPolicy": f"networkpolicies.{NETWORK}",
         "Deployment": "deployments", "StatefulSet": "statefulsets"}  # fmt: skip
SPACES = {NAMESPACE: tuple(KINDS), "eshop": ("Role", "RoleBinding")}
KUBERNETES = {"ConfigMap/kube-root-ca.crt"}  # in every namespace
LOCAL = {"NetworkPolicy/git-source-in", "NetworkPolicy/repo-server-to-git-source"}  # deployment/argocd/local-source.yaml


def subject(item: Object) -> list[tuple[str, str, str]]:
    return [(s["kind"], s["name"], s.get("namespace", "")) for s in item.get("subjects") or []]


def core(item: Object) -> Any:
    """What decides, without what Kubernetes adds."""
    kind = item["kind"]
    if kind == "ConfigMap":
        return item.get("data") or {}, item.get("binaryData") or {}
    if kind == "Role":
        return item.get("rules") or []
    if kind == "RoleBinding":
        return item["roleRef"]["kind"], item["roleRef"]["name"], subject(item)
    if kind == "NetworkPolicy":
        return item["spec"]
    pod = item["spec"]["template"]["spec"]
    programs = [(c["name"], c["image"], c.get("command"), c.get("args"), variables(c), c.get("envFrom"), c.get("resources"))
                for c in pod.get("initContainers", []) + pod["containers"]]  # fmt: skip
    return programs, pod.get("serviceAccountName"), pod.get("hostNetwork", False)


def variables(container: Object) -> dict[str, str]:
    """Name -> fixed value, or where it comes from."""
    result = {}
    for item in container.get("env", []):
        [source] = item.get("valueFrom", {"value": item.get("value", "")}).values()
        result[item["name"]] = source if isinstance(source, str) else f"{source.get('name')}/{source.get('key')}"
    return result


def named(documents: list[Object]) -> dict[str, Object]:
    return {f"{d['kind']}/{d['metadata']['name']}": d for d in documents}


def problems(target: Target, source: Source) -> list[str]:
    every = render.parse(render.without_definitions(install.fitted(target)))
    found = []
    for space, kinds in SPACES.items():
        wanted = named([d for d in every if d["kind"] in kinds and d["metadata"].get("namespace") == space])
        names = ",".join(KINDS[kind] for kind in kinds)
        live = named(json.loads(target.kubectl("-n", space, "get", names, "-o", "json").stdout)["items"])
        extra = live.keys() - wanted.keys() - KUBERNETES - (LOCAL if source.url != REPOSITORY else set())
        found += [f"{name} in {space}: unknown to Git" for name in sorted(extra)]
        found += [f"{name} in {space}: missing or changed by hand" for name, item in sorted(wanted.items())
                  if name not in live or core(live[name]) != core(item)]  # fmt: skip
    return found + project_problems(target, source)


def project_problems(target: Target, source: Source) -> list[str]:
    wanted = {d["metadata"]["name"]: d["spec"] for d in render.parse((FOLDER / "projects.yaml").read_text(encoding="utf-8"))}
    wanted["eshop"]["sourceRepos"] = [source.url]
    live = {d["metadata"]["name"]: d["spec"] for d in target.get("appprojects", namespace=NAMESPACE)["items"]}
    return [f"AppProject {name}: missing, changed or unknown" for name in sorted(wanted.keys() | live.keys())
            if filled(wanted.get(name)) != filled(live.get(name))]  # fmt: skip


def filled(spec: Object | None) -> Object | None:
    """An empty list and a missing one mean the same."""
    return None if spec is None else {key: value for key, value in spec.items() if value}
