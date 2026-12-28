"""Does Argo CD itself run as it is in Git? It does not manage its own objects, so nothing else would notice a change by hand.
`restore` sets back what was changed by hand; the rest changes nothing: the API server only completes the objects of Git with its defaults (`--dry-run=server`), so that every
field can be compared, also one that Git does not mention."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from typing import Any

from cluster_proofs.core import REPO, Target

from . import install, render
from .applications import APPLICATIONS, FOLDER, NAMESPACE, objects
from .foreign import binding_problems, pod_problems
from .rules_access import NETWORK
from .source import REPOSITORY, Source

Object = dict[str, Any]
KINDS = {"ConfigMap": "configmaps", "Role": "roles", "RoleBinding": "rolebindings", "NetworkPolicy": f"networkpolicies.{NETWORK}",
         "Service": "services", "Deployment": "deployments.apps", "StatefulSet": "statefulsets.apps"}  # fmt: skip
SPACES = {NAMESPACE: tuple(KINDS), "eshop": ("Role", "RoleBinding")}
KUBERNETES = {"ConfigMap/kube-root-ca.crt"}  # in every namespace
CLUSTER = "in-cluster"  # the only Secret in Git: which cluster and namespace Argo CD may use; nothing secret
SECRETS = {"argocd-secret", "argocd-redis", "argocd-initial-admin-secret"}  # their values are never read
SERVER = "Deployment/argocd-server"
MONITORING = REPO / "monitoring" / "kubernetes" / "access.yaml"  # may be installed or not; when it is, then exactly like this


def completed(target: Target, space: str, wanted: list[Object]) -> list[Object]:
    """The objects of Git as this API server would store them. Under other names, because the real ones exist."""
    end = "-in-git"
    renamed = [item | {"metadata": item["metadata"] | {"name": item["metadata"]["name"] + end}} for item in wanted]
    text = json.dumps({"apiVersion": "v1", "kind": "List", "items": renamed})
    found = objects(target.kubectl("-n", space, "create", "--dry-run=server", "-f", "-", "-o", "json", stdin=text).stdout)
    if len(found) != len(wanted):
        raise RuntimeError(f"the API server completed {len(found)} of {len(wanted)} objects")
    for item in found:
        item["metadata"]["name"] = item["metadata"]["name"].removesuffix(end)
    return found


def content(item: Object) -> Object:
    """Everything that decides: the whole object without its description, its state and the address that a Service was given."""
    found = {key: value for key, value in item.items() if key not in ("apiVersion", "kind", "metadata", "status")}
    if item["kind"] == "Service" and item["spec"].get("clusterIP") != "None":
        found["spec"] = {key: value for key, value in item["spec"].items() if key not in ("clusterIP", "clusterIPs")}
    return found


def named(documents: Iterable[Object]) -> dict[str, Object]:
    return {f"{d['kind']}/{d['metadata']['name']}": d for d in documents}


def in_git(target: Target, source: Source) -> list[Object]:
    documents = render.parse(render.without_definitions(install.fitted(target)))
    return documents + (render.file("local-source.yaml") if source.url != REPOSITORY else [])


def of_the_monitoring(target: Target, space: str, live: Iterable[str]) -> dict[str, Object]:
    """Its Role and RoleBinding in `eshop` (SHOP-089), as far as they exist: `cluster.sh monitoring` installs them, not Argo CD."""
    found = [d for d in render.parse(MONITORING.read_text(encoding="utf-8"))
             if space == "eshop" and d["metadata"]["namespace"] == space and f"{d['kind']}/{d['metadata']['name']}" in live]  # fmt: skip
    return named(completed(target, space, found)) if found else {}


def compared(target: Target, every: list[Object]) -> Iterator[tuple[str, str, Object | None, Object | None]]:
    """Namespace, name, the object in the cluster and the one in Git, for every kind in KINDS and the Secret in Git."""
    for space, kinds in SPACES.items():
        wanted = named(completed(target, space, [d for d in every if d["kind"] in kinds and d["metadata"].get("namespace") == space]))
        names = ",".join(KINDS[kind] for kind in kinds)
        live = named(objects(target.kubectl("-n", space, "get", names, "-o", "json").stdout))
        wanted |= of_the_monitoring(target, space, live)
        for name in sorted((live.keys() | wanted.keys()) - KUBERNETES):
            yield space, name, live.get(name), wanted.get(name)
    [cluster] = completed(target, NAMESPACE, [d for d in every if (d["kind"], d["metadata"]["name"]) == ("Secret", CLUSTER)])
    found = objects(target.kubectl("-n", NAMESPACE, "get", "secret", CLUSTER, "--ignore-not-found", "-o", "json").stdout)
    yield NAMESPACE, f"Secret/{CLUSTER}", found[0] if found else None, cluster


def restore(target: Target, source: Source) -> None:
    """`apply` keeps what somebody added by hand. This does not: every object that exists gets exactly the content that Git gives it. What is
    unknown to Git stays, and `verify` reports it."""
    for space, name, live, wanted in compared(target, in_git(target, source)):
        if live is None or wanted is None or content(live) == content(wanted):
            continue
        new = content(wanted)
        if name.startswith("Service/"):
            new["spec"] |= {key: live["spec"][key] for key in ("clusterIP", "clusterIPs") if key in live["spec"]}
        change = [{"op": "remove", "path": f"/{key}"} for key in content(live).keys() - new.keys()]
        change += [{"op": "add", "path": f"/{key}", "value": value} for key, value in new.items()]
        target.kubectl("-n", space, "patch", name.lower(), "--type=json", "-p", json.dumps(change))
        print(f"    {name} in {space}: a change by hand was undone")


def install_exactly(target: Target, source: Source) -> None:
    """First restore, then apply: merged with a change by hand, an object can be invalid, and `apply` would stop there."""
    install.prepare(target)
    restore(target, source)
    install.apply_all(target)


def problems(target: Target, source: Source) -> list[str]:
    every, found = in_git(target, source), []
    for space, name, live, wanted in compared(target, every):
        if wanted is None:
            found.append(f"{name} in {space}: unknown to Git")
            continue
        if name == SERVER and live and live["spec"].get("replicas") == 1:
            live["spec"]["replicas"] = 0
            found.append("the web page of Argo CD is running: end `argocd ui`")
        if live is None or content(live) != content(wanted):
            found.append(f"{name} in {space}: missing or changed by hand")
    workloads = {name for name in named(every) if name.startswith(("Deployment/", "StatefulSet/"))}
    local = {"Pod/git-source"} if source.url != REPOSITORY else set()
    found += secret_problems(target) + pod_problems(target, workloads | local) + binding_problems(target)
    return found + application_problems(target) + project_problems(target, source)


def secret_problems(target: Target) -> list[str]:
    """A Secret with a certain label adds a cluster or a repository. Only names are read here."""
    names = target.kubectl("-n", NAMESPACE, "get", "secrets", "-o", "jsonpath={.items[*].metadata.name}").stdout.split()
    return [f"Secret/{name} in {NAMESPACE}: unknown to Git" for name in sorted(set(names) - SECRETS - {CLUSTER})]


def application_problems(target: Target) -> list[str]:
    """Their content: verify.py."""
    names = {d["metadata"]["name"] for d in target.get("applications", namespace=NAMESPACE)["items"]}
    return [f"Application {name}: unknown to Git" for name in sorted(names - APPLICATIONS.keys())]


def project_problems(target: Target, source: Source) -> list[str]:
    wanted = {d["metadata"]["name"]: d["spec"] for d in render.parse((FOLDER / "projects.yaml").read_text(encoding="utf-8"))}
    wanted["eshop"]["sourceRepos"] = [source.url]
    live = {d["metadata"]["name"]: d["spec"] for d in target.get("appprojects", namespace=NAMESPACE)["items"]}
    return [f"AppProject {name}: missing, changed or unknown" for name in sorted(wanted.keys() | live.keys())
            if filled(wanted.get(name)) != filled(live.get(name))]  # fmt: skip


def filled(spec: Object | None) -> Object | None:
    """An empty list and a missing one mean the same."""
    return None if spec is None else {key: value for key, value in spec.items() if value}
