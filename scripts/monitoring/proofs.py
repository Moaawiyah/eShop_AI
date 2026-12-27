"""Live proofs of the alerts (SHOP-089): a throwaway copy of the shop with the real charts, the real monitoring beside it,
real causes. For each: the alert fires, exactly the expected mails arrive in Mailpit, and the alert ends. To be run by
hand (`scripts/cluster.sh monitoring proofs`): it takes more than an hour, most of it waiting for the alerts to end."""

from __future__ import annotations

import json
import time
from typing import Any, cast

from cluster_proofs import deploy
from cluster_proofs.core import NAMESPACE, Report, Target, wait_until
from gitops.source import Refused

from . import manifests, stack
from .causes import CAUSES, Cause

PROOF = "alerts"
HEARTBEAT_PROOF = "heartbeat"
NAMES = (*CAUSES, HEARTBEAT_PROOF)
MAIL_SECONDS = 60  # Alertmanager waits 30 s for more alerts of the same name
END_SECONDS = 1500  # 15 minutes looking back, 5 until the next mail of the same name, and a margin (dead letters: causes.py)


def firing(target: Target) -> set[str]:
    return {r["metric"]["alertname"] for r in stack.query(target, 'ALERTS{alertstate="firing"}')} - {stack.HEARTBEAT}


def subjects(target: Target) -> list[str]:
    run = target.kubectl("-n", NAMESPACE, "exec", "deployment/mailpit", "--", "wget", "-qO-",
                         "http://127.0.0.1:8025/api/v1/messages?limit=500", check=False)  # fmt: skip
    found = json.loads(run.stdout)["messages"] if run.returncode == 0 else []
    return [message["Subject"] for message in found if message["Subject"].startswith("[")]


def about(mails: list[str], word: str) -> set[str]:
    """Alert names in subjects such as `[FIRING:1] DependencyDown (database critical)`."""
    return {subject.split("] ", 1)[1].split(" ")[0] for subject in mails if subject.startswith(f"[{word}")} - {stack.HEARTBEAT}


def quiet(target: Target) -> bool:
    return wait_until(lambda: not firing(target), END_SECONDS, 10)


def prove_cause(target: Target, report: Report, name: str, cause: Cause) -> None:
    """Starts when nothing fires, so every mail that comes belongs to this cause."""
    if not report.add(PROOF, f"{name}: no alert before", quiet(target), ", ".join(sorted(firing(target)))):
        return
    before, started = len(subjects(target)), time.monotonic()
    with cast(Any, cause.run(target)):
        fired = wait_until(lambda: set(cause.alerts) <= firing(target), cause.seconds, 5)
        report.add(PROOF, f"{name}: {', '.join(cause.alerts)} fires", fired, f"after {time.monotonic() - started:.0f} s; all: {sorted(firing(target))}")
        time.sleep(MAIL_SECONDS)
        mails = subjects(target)
    if cause.mails != ("none",):
        new = mails[: len(mails) - before]  # the newest is first
        wanted = set(cause.mails or cause.alerts)
        report.add(PROOF, f"{name}: one mail for each expected alert and no other", about(new, "FIRING") == wanted
                   and len(new) == len(wanted), "; ".join(new))  # fmt: skip
    ended = wait_until(lambda: not set(cause.alerts) & firing(target), END_SECONDS, 10)
    report.add(PROOF, f"{name}: the alert ends", ended, f"{time.monotonic() - started:.0f} s after the start")
    if cause.mails != ("none",):
        solved = wait_until(lambda: wanted <= about(subjects(target), "RESOLVED"), 420, 10)
        report.add(PROOF, f"{name}: the mail about the end arrives", solved)


def prove_heartbeat(target: Target, report: Report) -> None:
    """`monitoring status` notices when nobody would be told."""
    report.add(HEARTBEAT_PROOF, "alerting works before", not stack.problems(target), "; ".join(stack.problems(target)))
    mail = any(stack.HEARTBEAT in subject for subject in subjects(target))
    report.add(HEARTBEAT_PROOF, "the mail that shows it has arrived", mail)
    for name in ("alertmanager", "prometheus"):
        target.kubectl("-n", manifests.NAMESPACE, "scale", f"deployment/{name}", "--replicas=0")
        found = stack.problems(target)
        report.add(HEARTBEAT_PROOF, f"without {name} the status is wrong", bool(found), "; ".join(found))
        target.kubectl("-n", manifests.NAMESPACE, "scale", f"deployment/{name}", "--replicas=1")
        target.kubectl("-n", manifests.NAMESPACE, "rollout", "status", f"deployment/{name}", "--timeout=180s")
    report.add(HEARTBEAT_PROOF, "alerting works again", wait_until(lambda: not stack.problems(target), 120, 5))


def prove(target: Target, only: list[str], *, keep: bool) -> Report:
    if stack.exists(target, "prometheus"):
        raise Refused("the monitoring is installed for the shop: run monitoring down first; the proofs install their own")
    report = Report()
    deploy.remove(target)
    try:
        deploy.install(target, report)
        stack.up(target, application=NAMESPACE)
        for name, cause in CAUSES.items():
            if not only or name in only:
                prove_cause(target, report, name, cause)
        if not only or HEARTBEAT_PROOF in only:
            prove_heartbeat(target, report)
        report.measurements["memory_bytes"] = {r["metric"]["job"]: int(r["value"][1]) for r in stack.query(target, "process_resident_memory_bytes")}
    finally:
        if not keep:
            stack.down(target)
            deploy.remove(target)
    return report
