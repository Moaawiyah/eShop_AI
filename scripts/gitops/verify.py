"""Does the cluster run what Git says? Reads only."""

from __future__ import annotations

from typing import Any

import watchdog_account
from cluster_proofs.core import COMPONENT, Target

from . import admission, applications, deployed, images, own
from .contents import named
from .source import Source, tag_at

APPLICATION_NAMESPACE = "eshop"
WORKLOADS = {"backend": "backend", "worker": "backend", "frontend": "frontend", "watchdog": "backend"}  # component -> image


def definition_problems(name: str, application: dict[str, Any], source: Source) -> list[str]:
    """The Applications are not managed by Argo CD, so nothing else would notice a change to them."""
    expected, found = applications.wanted(name, source)["spec"], application["spec"]
    if found["source"] != expected["source"]:
        return [f"{name}: follows {applications.followed(application)}, or uses other values than in Git"]
    if application["metadata"].get("finalizers"):
        return [f"{name}: deleting it would delete the application too (finalizer)"]
    return [] if found == expected else [f"{name}: its definition was changed in the cluster"]


def pod_problems(target: Target, component: str, tag: str) -> list[str]:
    reference = f"eshop-local/{WORKLOADS[component]}:{tag}"
    known = images.in_node(target, reference)
    pods = target.get("pods", "-l", f"{COMPONENT}={component}", namespace=APPLICATION_NAMESPACE)["items"]
    pods = [pod for pod in pods if "deletionTimestamp" not in pod["metadata"]]
    problems = [] if pods else [f"{component}: no pod"]
    for pod in pods:
        name = pod["metadata"]["name"]
        for container in pod["spec"]["containers"]:
            if container["image"] != reference:
                problems.append(f"{name}: runs {container['image']}, Git says {tag}")
        for status in pod.get("status", {}).get("containerStatuses", []):
            # The tag alone could have been loaded again with other content after the pod started.
            if (image := status.get("imageID", "")) and image.rsplit("@", 1)[-1] not in known:  # empty: never started
                problems.append(f"{name}: its image is not the one that is loaded as {tag}")
            if not status.get("ready"):
                waiting = status.get("state", {}).get("waiting", {}).get("reason", "")
                problems.append(f"{name}: not ready{f' ({waiting})' if waiting else ''}")
    return problems


def parts(source: Source) -> list[str]:
    """The charts before SHOP-090 have no Watchdog: a rollback to one of them needs no pod of it."""
    watched = "Deployment/watchdog" in named(deployed.rendered("eshop-app", source))
    return [component for component in WORKLOADS if component != "watchdog" or watched]


def problems(target: Target, source: Source) -> list[str]:
    found: list[str] = []
    for name in applications.APPLICATIONS:
        applications.refresh(target, name)
        application = applications.live(target, name)
        found += definition_problems(name, application, source)
        if (state := applications.state(application)) not in applications.DONE:
            found.append(f"{name}: {', '.join(state)}")
        if (revision := application.get("status", {}).get("sync", {}).get("revision", "")) != source.commit:
            found.append(f"{name}: uses commit {revision[:12] or '(none)'}, Git is at {source.commit[:12]}")
    found += [*admission.problems(target), *admission.unapproved(target), *own.problems(target, source), *deployed.problems(target, source)]
    tag, components = tag_at(source.commit), parts(source)
    for component in components:
        found += (missing := pod_problems(target, component, tag))
        if component == "watchdog" and not missing:
            found += watchdog_account.problems(target, APPLICATION_NAMESPACE)
    if not found:
        print(f"    commit {source.commit[:12]}, image tag {tag}: {', '.join(components)} run exactly that")
    return found
