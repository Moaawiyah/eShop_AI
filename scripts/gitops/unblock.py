"""Ends a sync that waits for a migration whose image is missing. Argo CD reads a revert only after that sync, and the Job
would wait for its limit of 10 minutes. A migration that has started is never stopped: every doubt refuses."""

from __future__ import annotations

import json
from typing import Any

from cluster_proofs.core import COMPONENT, Target, wait_until
from cluster_proofs.lock import images_unchanged

from .applications import APPLICATIONS, NAMESPACE, live, refresh, wait_for
from .source import Refused

NAME = "eshop-app"
MISSING = "ErrImageNeverPull"


def never_started(pod: dict[str, Any]) -> bool:
    """Kubernetes itself says that the only container waits for an image that is not there, and never ran before."""
    statuses = pod.get("status", {}).get("containerStatuses", [])
    return len(statuses) == 1 and all(
        status.get("state", {}).keys() == {"waiting"} and status["state"]["waiting"].get("reason") == MISSING
        and not status.get("lastState") and not status.get("restartCount") and not status.get("containerID")
        for status in statuses
    )  # fmt: skip


def in_the_node(target: Target) -> set[str]:
    """All images by name. A node that does not answer is an error and not an empty list."""
    listed = json.loads(target.node_exec("crictl", "images", "-o", "json"))["images"]
    return {name.removeprefix("docker.io/") for image in listed for name in image.get("repoTags") or []}


def require_no_migration(target: Target) -> None:
    pods = target.get("pods", "-l", f"{COMPONENT}=migrate", namespace="eshop")["items"]
    if not pods or not all(never_started(pod) for pod in pods):
        raise Refused("the migration is not waiting for a missing image, so it may be running. Nothing was stopped; wait for its end")
    if {container["image"] for pod in pods for container in pod["spec"]["containers"]} & in_the_node(target):
        raise Refused("the image is in the cluster now, so the migration starts by itself. Nothing was stopped")


def end_waiting_sync(target: Target, operation: dict[str, Any]) -> None:
    require_no_migration(target)
    # What `argocd app terminate-op` does. The tests refuse the change if that sync ended or another one began meanwhile.
    path = "/status/operationState"
    change = [{"op": "test", "path": f"{path}/phase", "value": "Running"},
              {"op": "test", "path": f"{path}/startedAt", "value": operation["startedAt"]},
              {"op": "replace", "path": f"{path}/phase", "value": "Terminating"}]  # fmt: skip
    target.kubectl("-n", NAMESPACE, "patch", "application", NAME, "--type=json", "-p", json.dumps(change))
    if not wait_until(lambda: "operation" not in live(target, NAME), 120):
        raise Refused("Argo CD did not end the sync within 2 minutes: scripts/cluster.sh argocd status")
    print(f"==> The waiting sync of {NAME} was ended; no migration had started")


def unblock(target: Target) -> None:
    application = live(target, NAME)
    operation = application.get("status", {}).get("operationState", {})
    if "operation" not in application or operation.get("phase") != "Running":
        raise Refused(f"no sync of {NAME} is running. Nothing was stopped")
    with images_unchanged(target.state):  # `cluster.sh images` loads the missing one before the check or after the end
        end_waiting_sync(target, operation)
    refresh(target, NAME)
    blocked = operation.get("syncResult", {}).get("revision") or operation.get("operation", {}).get("sync", {}).get("revision")
    if live(target, NAME)["status"]["sync"].get("revision") == blocked:
        print(f"    Git still names the missing images (commit {str(blocked)[:12]}): merge the revert, Argo CD then deploys it")
        return
    wait_for(target, NAME, APPLICATIONS[NAME])
