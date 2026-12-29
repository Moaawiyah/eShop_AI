"""The projects and Applications of deployment/argocd: applying, waiting and starting a sync."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from cluster_proofs.core import REPO, Target, wait_until

from .source import BRANCH, LOCAL_BRANCH, REPOSITORY, Refused, Source, checked

FOLDER = REPO / "deployment" / "argocd"
NAMESPACE = "argocd"
# In this order: the migration of the second needs the database of the first. Seconds: longest wait for each.
APPLICATIONS = {"eshop-data": 420, "eshop-app": 2700}  # three migrations and one start, 10 minutes each, and pauses
GIVE_UP = 120  # Degraded for so long: Kubernetes itself has already waited 10 minutes for the new pods
# "none": this commit needed no sync, because the cluster already matched it. After the revert of a commit whose migration failed,
# and after installing Argo CD again.
DONE = {("Synced", "Healthy", "Succeeded"), ("Synced", "Healthy", "none")}
# What a rollback leaves: Argo CD removes nothing of `eshop-data`, and it has no right to delete a Service.
STAYING = {"eshop-app": {"Service"}}
REMOVABLE = ("NetworkPolicy", "Service")
REFRESH = "argocd.argoproj.io/refresh"
Object = dict[str, Any]


def objects(text: str) -> list[Object]:
    """What kubectl writes with `-o json`: one object after the other, or a list."""
    decoder, position = json.JSONDecoder(), 0
    found: list[Object] = []
    while (position := len(text) - len(text[position:].lstrip())) < len(text):
        item, position = decoder.raw_decode(text, position)
        found += item["items"] if "items" in item else [item]
    return found


def loaded(path: Path) -> list[Object]:
    """kubectl reads the YAML; no cluster is asked."""
    run = subprocess.run(["kubectl", "patch", "--local", "-f", str(path), "--type=merge", "-p", "{}", "-o", "json"],
                         capture_output=True, text=True, check=True)  # fmt: skip
    return objects(run.stdout)


def committed(name: str) -> Object:
    """The Application as it is in Git."""
    [application] = loaded(FOLDER / "apps" / f"{name}.yaml")
    return application


def put(target: Target, item: Object) -> None:
    """Exactly this object. `apply` alone would keep what somebody added by hand, for example a parameter for Helm."""
    target.kubectl("apply", "-f", "-", stdin=json.dumps(item))
    exact = [{"op": "replace", "path": "/spec", "value": item["spec"]}, {"op": "add", "path": "/metadata/finalizers", "value": []}]
    target.kubectl("-n", NAMESPACE, "patch", item["kind"].lower(), item["metadata"]["name"], "--type=json", "-p", json.dumps(exact))


def wanted(name: str, source: Source) -> Object:
    """The committed Application; only for a test it follows something else than `main`."""
    application = committed(name)
    application["spec"]["source"] |= {"repoURL": source.url, "targetRevision": source.revision}
    return application


def live(target: Target, name: str) -> Object:
    return target.get("application", name, namespace=NAMESPACE)


def exists(target: Target, name: str) -> bool:
    return bool(target.kubectl("-n", NAMESPACE, "get", "application", name, "--ignore-not-found", "-o", "name").stdout)


def apply_projects(target: Target, source: Source) -> None:
    for project in loaded(FOLDER / "projects.yaml"):
        if project["metadata"]["name"] == "eshop":
            project["spec"]["sourceRepos"] = [source.url]  # for a test instead of the public repository, not in addition to it
        put(target, project)


def refresh(target: Target, name: str) -> None:
    """Argo CD looks into Git now instead of within the next three minutes."""
    target.kubectl("-n", NAMESPACE, "annotate", "application", name, f"{REFRESH}=normal", "--overwrite")
    if not wait_until(lambda: REFRESH not in live(target, name)["metadata"].get("annotations", {}), 120):
        raise Refused(f"Argo CD did not compare {name} with Git within 2 minutes: scripts/cluster.sh argocd status")


def state(application: Object) -> tuple[str, str, str]:
    """Sync status, health and the phase of the last sync, all for the source in the specification."""
    status, source = application.get("status", {}), application["spec"]["source"]
    compared = status.get("sync", {}).get("comparedTo", {}).get("source", {})
    if (compared.get("repoURL"), compared.get("targetRevision")) != (source["repoURL"], source["targetRevision"]):
        return "Unknown", "Unknown", "not compared yet"
    operation = status.get("operationState", {})
    revision = operation.get("syncResult", {}).get("revision") or operation.get("operation", {}).get("sync", {}).get("revision")
    phase = operation.get("phase", "none")
    if phase in ("Failed", "Error") and revision != status["sync"].get("revision"):
        phase = "none"  # that was an older commit
    return status["sync"].get("status", "Unknown"), status.get("health", {}).get("status", "Unknown"), phase


class Stays(Refused):
    """The commit runs, and objects are left that Argo CD may not remove. No success: somebody has to look at them."""

    def __init__(self, commit: str, found: list[Object]) -> None:
        self.commit, self.found = checked(commit), found
        safe = [r for r in found if removable(r)]
        lines = [f"  kubectl -n eshop delete {kind.lower()} {' '.join(names)}" for kind in REMOVABLE
                 if (names := sorted({r["name"] for r in safe if r["kind"] == kind}))]  # fmt: skip
        lines += [f"  {ascii(str(r.get('kind'))[:60])} {ascii(str(r.get('name'))[:120])} in {ascii(str(r.get('namespace'))[:60])}: no command for this one, "
                  "it may hold data. Ask first" for r in found if r not in safe]  # fmt: skip
        super().__init__("\n".join([f"commit {commit[:12]} runs, but these objects are not in it, and Argo CD may not remove them. Compare the names "
                                    "with the release that brought them, then:", *lines, "  scripts/cluster.sh argocd verify"]))  # fmt: skip


def removable(resource: Object) -> bool:
    """The text comes from the cluster and ends in a command to copy: only two kinds without data, and only names that Kubernetes allows."""
    name = resource.get("name")
    return (resource.get("kind") in REMOVABLE and resource.get("namespace") == "eshop" and isinstance(name, str) and len(name) <= 253
            and re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", name) is not None)  # fmt: skip


def left_over(name: str, application: Object) -> list[Object]:
    """When nothing else differs from Git. Whatever Argo CD removes by itself is not part of it."""
    different = [r for r in application["status"].get("resources", []) if r.get("status") == "OutOfSync"]
    known = STAYING.get(name)
    return different if all(r.get("requiresPruning") and (known is None or r.get("kind") in known) for r in different) else []


def wait_for(target: Target, name: str, seconds: float, pause: float = 3) -> None:
    deadline, shown = time.monotonic() + seconds, ""
    degraded = 0.0
    while True:
        application = live(target, name)
        found = state(application)
        if found in DONE:
            print(f"    {name}: Synced, Healthy, commit {application['status']['sync']['revision'][:12]}", flush=True)
            return
        if found[:2] == ("OutOfSync", "Healthy") and found[2] in ("Succeeded", "none") and (stays := left_over(name, application)):
            raise Stays(application["status"]["sync"]["revision"], stays)
        if (text := ", ".join(found)) != shown:
            print(f"    {name}: {text}", flush=True)
            shown = text
        message = application.get("status", {}).get("operationState", {}).get("message", "")
        if found[2] in ("Failed", "Error"):
            raise Refused(f"the sync of {name} failed and is not repeated: {message[-400:]} (docs/GITOPS.md, recovery)")
        if found != ("Synced", "Degraded", "Succeeded"):
            degraded = 0.0
        elif time.monotonic() - (degraded := degraded or time.monotonic()) > GIVE_UP:
            raise Refused(f"{name}: the new pods do not start (docs/GITOPS.md, recovery). See kubectl -n eshop get pods")
        if time.monotonic() > deadline:
            raise Refused(f"{name} is not healthy after {seconds:.0f} s ({text}): {message[-400:]}")
        time.sleep(pause)


def deploy(target: Target, source: Source) -> None:
    apply_projects(target, source)
    stays: list[Object] = []
    for name, seconds in APPLICATIONS.items():
        put(target, wanted(name, source))
        refresh(target, name)
        try:
            wait_for(target, name, seconds)
        except Stays as error:  # the others are deployed all the same
            print(f"    {name}: Healthy, commit {error.commit[:12]}, with objects that are not in it", flush=True)
            stays += error.found
    if stays:
        for name in APPLICATIONS:  # both, before anybody reads that this commit runs
            if (seen := live(target, name)["status"]["sync"].get("revision")) != source.commit:
                raise Refused(f"{name}: Argo CD compared commit {ascii(str(seen)[:12])} and not {source.commit[:12]}: scripts/cluster.sh argocd verify")
        raise Stays(source.commit, stays)


def start_sync(target: Target, name: str) -> None:
    """The same sync that Argo CD starts by itself. Needed after a failed one: it doesn't repeat a commit that failed. Returns when
    all objects are written, which is before the new pods are ready."""
    policy = committed(name)["spec"]["syncPolicy"]
    operation = {"initiatedBy": {"username": "cluster.sh"}, "retry": policy["retry"],
                 "sync": {"prune": policy["automated"]["prune"], "syncOptions": policy["syncOptions"]}}  # fmt: skip
    target.kubectl("-n", NAMESPACE, "patch", "application", name, "--type=merge", "-p", json.dumps({"operation": operation}))
    # Argo CD removes `operation` at the end, after the last repeat. Until it starts, the old result stays visible.
    if not wait_until(lambda: "operation" not in live(target, name), APPLICATIONS[name]):
        raise Refused(f"the sync of {name} did not end within {APPLICATIONS[name]} s: scripts/cluster.sh argocd status")
    last = live(target, name).get("status", {}).get("operationState", {})
    if last.get("phase") != "Succeeded":
        raise Refused(f"the sync of {name} failed and is not repeated: {last.get('message', '')[-400:]} (docs/GITOPS.md, recovery)")


def followed(application: Object) -> str:
    source = application["spec"]["source"]
    if (source["repoURL"], source["targetRevision"]) == (REPOSITORY, BRANCH):
        return f"{BRANCH} on GitHub"
    where = "this computer" if source["targetRevision"] == LOCAL_BRANCH else source["repoURL"]
    return f"TEST SOURCE, not {BRANCH}: {source['targetRevision']} from {where}"
