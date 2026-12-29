"""`argocd sync`: a sync by hand that also removes what somebody added inside an object of the shop. Argo CD itself keeps such an
addition (deployed.py finds it)."""

from __future__ import annotations

import json

from cluster_proofs.core import Target, wait_until

from . import applications, deployed
from .contents import Object, set_back
from .source import Refused, Source


def require_source(target: Target, name: str, source: Source) -> None:
    application = applications.live(target, name)
    follows = application["spec"]["source"]
    if (follows["repoURL"], follows["targetRevision"]) != (source.url, source.revision):
        raise Refused(f"{name} follows {applications.followed(application)}, and this command was asked for {source.revision} from {source.url}. "
                      "Nothing was changed. A test source needs its --local REF or --revision BRANCH here too")  # fmt: skip


def require_commit(target: Target, name: str, source: Source) -> None:
    revision = applications.live(target, name).get("status", {}).get("sync", {}).get("revision")
    if revision != source.commit:
        raise Refused(f"Argo CD sees commit {str(revision)[:12]!r} for {name}, this computer {source.commit[:12]}. Nothing was changed. Was something "
                      "merged just now? Then repeat. A test source: name the commit that was installed")  # fmt: skip


def require_deployed(target: Target, name: str, source: Source) -> None:
    """No update is running or waiting, and the last one brought exactly this commit. Otherwise the new Deployments could come before
    their migration. The values of the cluster are only compared: whoever has taken Argo CD over can write them."""
    application = applications.live(target, name)
    status = application.get("status", {})
    last = status.get("operationState", {})
    commits = {status.get("sync", {}).get("revision"), last.get("syncResult", {}).get("revision")}
    if "operation" in application or last.get("phase") != "Succeeded" or commits != {source.commit}:
        raise Refused(f"{name} is being updated, or does not run commit {source.commit[:12]}. Additions by hand may still be there: "
                      "wait for the update, then repeat")  # fmt: skip


def replace_stuck(target: Target, name: str) -> None:
    """The single pod of a StatefulSet. Kubernetes waits until a broken pod is ready before it replaces it, so forever. Its volume stays."""

    def current() -> Object:
        found: Object = json.loads(target.kubectl("-n", deployed.SPACE, "get", f"statefulset/{name}", "-o", "json").stdout)
        return found

    if not wait_until(lambda: current()["status"].get("observedGeneration") == current()["metadata"]["generation"], 60):
        raise Refused(f"Kubernetes does not process the change of StatefulSet/{name}: kubectl -n {deployed.SPACE} get statefulset")
    text = target.kubectl("-n", deployed.SPACE, "get", f"pod/{name}-0", "--ignore-not-found", "-o", "json").stdout
    if not text.strip():
        return
    pod = json.loads(text)
    ready = any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", []))
    if not ready and pod["metadata"]["labels"].get("controller-revision-hash") != current()["status"].get("updateRevision"):
        target.kubectl("-n", deployed.SPACE, "delete", f"pod/{name}-0", timeout=120)


def restore(target: Target, name: str, source: Source) -> None:
    require_deployed(target, name, source)
    different, refused = deployed.compared(target, name, source)
    for key, (live, wanted) in different.items():
        require_deployed(target, name, source)  # again: something may have been merged meanwhile
        set_back(target, deployed.SPACE, key, live, wanted)
        if key.startswith("StatefulSet/"):  # at once: when anything below stops the command, the next one sees no difference here
            replace_stuck(target, key.removeprefix("StatefulSet/"))
    if refused:
        raise Refused("additions by hand may still be there:\n" + "\n".join(refused))
    for key in different:
        if key.startswith(deployed.STARTS_PODS):
            target.kubectl("-n", deployed.SPACE, "rollout", "status", key.lower(), "--timeout=300s", timeout=320)


def sync(target: Target, name: str, source: Source) -> None:
    """Healthy comes last: an addition may be the reason why the pods do not start."""
    require_source(target, name, source)
    applications.refresh(target, name)
    require_commit(target, name, source)
    applications.start_sync(target, name)
    restore(target, name, source)
    applications.wait_for(target, name, applications.APPLICATIONS[name])
