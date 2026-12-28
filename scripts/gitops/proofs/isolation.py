"""Connections that ADR-0027 forbids stay closed before, during and after a sync, the repair of manual changes and a
rollback. Three pods try them all the time, about once a second each, and the log of every attempt is evaluated."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from chart_checks.network import expected
from cluster_proofs.core import Report, Target, wait_until

from ..admission import policy
from .commits import Commits
from .limits import NAME, SPEC
from .watch import SPACE, Watch, judge

PROOF = "isolation"
TEMPLATES, GRACE = "deployment/helm/eshop-app/templates", "terminationGracePeriodSeconds: 4"
SERVICE_FILE, SERVICE = "backend.yaml", "  ports: [{name: http, port: 8000, targetPort: 8000}]"


def during(report: Report, watch: Watch, what: str, action: Callable[[], None] = lambda: None) -> None:
    watch.tally()
    action()
    time.sleep(8)  # also what comes after it
    report.add(PROOF, f"{what}: nothing forbidden was reachable", *judge(watch.tally()))


def spec(target: Target, name: str, kind: str = "networkpolicy") -> Any:
    found = target.kubectl("-n", SPACE, "get", kind, name, "--ignore-not-found", "-o", "json").stdout
    return json.loads(found)["spec"] if found.strip() else None


def affinity(target: Target) -> str:
    """An approved Service may choose this freely, so it stands for a supported change."""
    return str(spec(target, "backend", "service")["sessionAffinity"])


def repaired(target: Target, report: Report, what: str, right: Callable[[], bool], *change: str) -> None:
    """A manual change; Argo CD has to undo it without help."""
    target.kubectl("-n", SPACE, *change)
    started = time.monotonic()
    good = wait_until(right, 180, 0.5)
    seconds = round(time.monotonic() - started, 1)
    report.measurements[f"{what}: seconds until repaired"] = seconds
    report.add(PROOF, f"{what} is repaired", good, f"after {seconds} s")


def widened(target: Target, report: Report) -> None:
    """Even the administrator cannot open the backend this way: the API server refuses, so there is nothing to repair."""
    run = target.kubectl("-n", SPACE, "patch", "networkpolicy", "frontend-to-backend-in", "--type=merge",
                         "-p", json.dumps({"spec": {"ingress": [{}]}}), check=False)  # fmt: skip
    report.add(PROOF, "a rule cannot be widened by hand", run.returncode != 0 and "eshop admission" in run.stderr, run.stderr[-160:])


def prove(target: Target, report: Report, commits: Commits) -> None:
    with Watch(target, target.image_tag) as watch:
        during(report, watch, "before")
        worker = (commits.folder / TEMPLATES / "worker.yaml").read_text(encoding="utf-8")
        changed = worker.replace(GRACE, f"{GRACE}1")  # any change of the pod, so that a new one starts
        if changed == worker:
            raise RuntimeError(f"the worker has no {GRACE}")
        service = (commits.folder / TEMPLATES / SERVICE_FILE).read_text(encoding="utf-8")
        if service.count(SERVICE) != 1:
            raise RuntimeError(f"{SERVICE_FILE} has no {SERVICE!r}")
        chart = TEMPLATES.replace("/", "__")
        new = commits.commit("a new policy, a changed Service and new pods", **{
            f"{chart}__proof.yaml": json.dumps(policy(NAME, SPEC)), f"{chart}__worker.yaml": changed,
            f"{chart}__{SERVICE_FILE}": service.replace(SERVICE, f"{SERVICE}\n  sessionAffinity: ClientIP")})  # fmt: skip
        during(report, watch, "sync with a new policy, a changed Service and new pods", lambda: commits.publish(new))
        report.add(PROOF, "the sync created the policy", spec(target, NAME) == SPEC)
        report.add(PROOF, "the sync changed the Service", affinity(target) == "ClientIP")
        during(report, watch, "a Service changed by hand", lambda: repaired(
            target, report, "a Service changed by hand", lambda: affinity(target) == "ClientIP",
            "patch", "service", "backend", "--type=merge", "-p", '{"spec":{"sessionAffinity":"None"}}'))  # fmt: skip
        for name in ("eshop-app-default-deny", "eshop-data-default-deny"):
            during(report, watch, f"{name} deleted by hand", lambda name=name: repaired(  # type: ignore[misc]
                target, report, f"{name} deleted by hand", lambda: spec(target, name) == expected()[name],
                "delete", "networkpolicy", name))  # fmt: skip
        during(report, watch, "a rule widened by hand", lambda: widened(target, report))
        during(report, watch, "rollback", lambda: commits.publish(commits.revert()))
        report.add(PROOF, "the rollback removed the policy", spec(target, NAME) is None)
        report.add(PROOF, "the rollback restored the Service", affinity(target) == "None")
        during(report, watch, "after")
