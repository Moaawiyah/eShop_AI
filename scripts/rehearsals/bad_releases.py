"""Releases that go wrong, each rolled back as docs/GITOPS.md says, while customers order (SHOP-091). How Argo CD behaves then
was proven with SHOP-087; new here are the orders, the alert that tells somebody, and the measured way back."""

from __future__ import annotations

import time
from dataclasses import dataclass

from cluster_proofs.core import COMPONENT, Report, Target, wait_until
from gitops import applications, unblock, verify
from gitops.proofs.commits import Commits
from gitops.source import LOCAL_REPOSITORY, TAG_FILE, Refused, Source, tag_at

from . import books
from .failures import monitoring
from .rollback import SPACE, Rehearsal
from .work import Work

CHART = "deployment/helm/eshop-app/templates"
NO_IMAGE = "0" * 12
PAUSE = 20.0  # three customers who order about every 6 s: nothing that serves them is replaced
ALERT_SECONDS = 420  # 3 to 5 minutes until it fires, and the next evaluation


@dataclass(frozen=True)
class Release:
    file: str
    old: str
    new: str
    part: str  # whose pod shows the problem
    word: str  # what Kubernetes writes for it
    alert: str = ""  # as monitoring.rounds.firing names it; empty: none exists


def releases(tag: str) -> dict[str, Release]:
    return {
        "missing image": Release(TAG_FILE, tag, NO_IMAGE, "migrate", unblock.MISSING, "PodRestarting container=migrate"),
        # No rule looks at Jobs. Argo CD shows it, and `argocd verify` after the merge.
        "failed migration": Release(f"{CHART}/migrate.yaml", "alembic, upgrade, head", "alembic, upgrade, none", "migrate", "Error"),
        "unhealthy revision": Release(f"{CHART}/worker.yaml", "python, -m, app.worker]", "python, -m, app.none]", "worker", "CrashLoopBackOff",
                                      "TargetDown job=worker"),
    }  # fmt: skip


def edited(commits: Commits, message: str, release: Release) -> str:
    """The bad release on top of the older version."""
    commits.git("checkout", "--quiet", "--detach", commits.base)
    text = (commits.folder / release.file).read_text(encoding="utf-8")
    if text.count(release.old) != 1:
        raise RuntimeError(f"{release.file} does not contain {release.old!r} exactly once")
    return commits.commit(message, **{release.file.replace("/", "__"): text.replace(release.old, release.new)})


def alarmed(target: Target, report: Report, ledger: books.Books, name: str, alert: str, started: float) -> None:
    rounds = monitoring("rounds")
    if not alert:
        report.measurements[f"{name}: alerts, none is expected"] = sorted(rounds.firing(target))
        return
    fired = wait_until(lambda: alert in rounds.firing(target), ALERT_SECONDS, 5)
    report.add(name, f"{alert} fires", fired, f"after {time.monotonic() - started:.0f} s")
    word = alert.split()[0]
    mailed = wait_until(lambda: any(s.startswith("[FIRING") and word in s for s in ledger.subjects()), 90, 5)
    report.add(name, "its mail arrives", mailed)


def rehearse(rehearsal: Rehearsal, name: str, release: Release, *, alerts: bool) -> None:
    target, report, commits, shoppers = rehearsal.target, rehearsal.report, rehearsal.commits, rehearsal.shoppers
    mails, work, started = rehearsal.books.mails(), Work(target), time.monotonic()
    commits.offer(edited(commits, name, release))
    applications.refresh(target, unblock.NAME)

    def shows() -> bool:
        return release.word in target.kubectl("-n", SPACE, "get", "pods", "-l", f"{COMPONENT}={release.part}", "--no-headers").stdout

    report.add(name, "the problem shows", wait_until(shows, 300, 1), f"after {time.monotonic() - started:.0f} s")
    work.ask_for_mails(shoppers)
    if alerts:
        alarmed(target, report, rehearsal.books, name, release.alert, started)

    def publish(revert: str) -> None:
        if release.word == unblock.MISSING:  # otherwise Argo CD reads the revert only after 10 minutes
            commits.offer(revert)
            unblock.unblock(target)
        commits.publish(revert)

    rehearsal.back(name, publish)
    rehearsal.saw(name, started, PAUSE)
    work.finish()
    books.prove_mails(rehearsal.books, report, name, mails, work.accepted, work.unclear, 120)


def prove(target: Target, old: Source, report: Report, *, alerts: bool) -> None:
    if old.url != LOCAL_REPOSITORY:
        raise Refused("the rehearsal changes what is deployed, so it needs a test source: deploy --local REF")
    if alerts and not monitoring("stack").exists(target, "prometheus"):
        raise Refused("nobody would be told: run scripts/cluster.sh monitoring up first, or use --without-alerts")
    if found := verify.problems(target, old):
        raise Refused(f"start from a healthy shop, scripts/cluster.sh deploy --local REF: {'; '.join(found[:3])}")
    if not alerts:
        report.measurements["alerts"] = "NOT CHECKED: the monitoring did not run"
    with Commits(target, old.commit) as commits:
        rehearsal = Rehearsal(target, report, old, commits)
        with rehearsal.shoppers as shoppers:
            for name, release in releases(tag_at(old.commit)).items():
                rehearse(rehearsal, name, release, alerts=alerts)
        rehearsal.books.prove(report, "bad releases", shoppers.attempts, [person.customer.email for person in shoppers.people])
