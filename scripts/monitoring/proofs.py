"""Live proofs of the alerts (SHOP-089): a throwaway copy of the shop with the real charts, the real monitoring beside it,
real causes. For each: the alert fires, exactly the expected mails arrive in Mailpit, and the alert ends. To be run by
hand (`scripts/cluster.sh monitoring proofs`): it takes more than an hour, most of it waiting (rounds.py, docs/MONITORING.md)."""

from __future__ import annotations

from cluster_proofs import deploy
from cluster_proofs.core import NAMESPACE, Report, Target, wait_until
from gitops.source import Refused

from . import manifests, rounds, stack
from .causes import CAUSES

HEARTBEAT_PROOF = "heartbeat"
NAMES = (*CAUSES, HEARTBEAT_PROOF)


def heartbeat_mail(target: Target) -> bool:
    return wait_until(lambda: any(stack.HEARTBEAT in subject for subject in rounds.subjects(target)), 60, 3)


def prove_heartbeat(target: Target, report: Report) -> None:
    """`monitoring status` notices when nobody would be told."""
    report.add(HEARTBEAT_PROOF, "alerting works before", not stack.problems(target), "; ".join(stack.problems(target)))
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
        # Before the rounds: one of them replaces Mailpit, which loses its mails, and the next one of this kind comes in 12 hours.
        report.add(HEARTBEAT_PROOF, "the mail that shows that alerting works has arrived", heartbeat_mail(target))
        waiting: list[rounds.Open] = []
        for names in rounds.ROUNDS:
            if chosen := {name: CAUSES[name] for name in names if not only or name in only}:
                rounds.run(target, report, chosen, waiting)
        rounds.settle(target, report, waiting)
        if not only or HEARTBEAT_PROOF in only:
            prove_heartbeat(target, report)
        report.measurements["memory_bytes"] = {r["metric"]["job"]: int(r["value"][1]) for r in stack.query(target, "process_resident_memory_bytes")}
    finally:
        if not keep:
            stack.down(target)
            deploy.remove(target)
    return report
