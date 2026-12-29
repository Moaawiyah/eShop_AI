"""Releases that go wrong, each rolled back as docs/GITOPS.md says, while customers order (SHOP-091). How Argo CD behaves then
was proven with SHOP-087; new here are the orders, the alert that tells somebody, and the measured way back."""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass

from cluster_proofs.core import COMPONENT, Report, Target, wait_until
from gitops import applications, unblock, verify
from gitops.proofs.commits import Commits
from gitops.source import LOCAL_REPOSITORY, TAG_FILE, Refused, Source, tag_at

from . import books, stops
from .failures import monitoring
from .rollback import SPACE, Rehearsal
from .work import Work

CHART = "deployment/helm/eshop-app/templates"
NO_IMAGE = "0" * 12
PAUSE = 20.0  # three customers who order about every 6 s: nothing that serves them is replaced
ALERT_SECONDS = 420  # the slowest, MigrationFailed: two attempts, 2 minutes, and the next look at the numbers
QUIET_SECONDS = 600  # an alert ends within minutes of the repair, and its mail comes up to 5 minutes later


@dataclass(frozen=True)
class Release:
    edits: tuple[tuple[str, str, str], ...]  # file, old and new text
    part: str  # whose pod shows the problem
    word: str  # what Kubernetes writes for it
    alert: str  # as monitoring.rounds.firing names it


def releases(tag: str) -> dict[str, Release]:
    """The two with the same alert are not neighbours: the first has to end before the other can be told apart."""
    worker = f"{CHART}/worker.yaml"
    return {
        "missing image": Release(((TAG_FILE, tag, NO_IMAGE),), "migrate", unblock.MISSING, "MigrationFailed"),
        "unhealthy revision": Release(((worker, "python, -m, app.worker]", "python, -m, app.none]"),), "worker", "CrashLoopBackOff",
                                      "TargetDown job=worker"),
        # Argo CD starts no sync for a changed migration alone (docs/GITOPS.md section 3), so the worker changes too.
        "failed migration": Release(((f"{CHART}/migrate.yaml", "alembic, upgrade, head", "alembic, upgrade, none"),
                                     (worker, "terminationGracePeriodSeconds: 40", "terminationGracePeriodSeconds: 41")),
                                    "migrate", "Error", "MigrationFailed"),
    }  # fmt: skip


def edited(commits: Commits, message: str, release: Release) -> str:
    """The bad release on top of the older version."""
    commits.git("checkout", "--quiet", "--detach", commits.base)
    files = {}
    for file, old, new in release.edits:
        text = (commits.folder / file).read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise RuntimeError(f"{file} does not contain {old!r} exactly once")
        files[file.replace("/", "__")] = text.replace(old, new)
    return commits.commit(message, **files)


def told(ledger: books.Books, alert: str, word: str) -> int:
    """How many mails say that this alert began (`FIRING`) or ended (`RESOLVED`)."""
    count: int = monitoring("rounds").about(ledger.subjects(), word)[alert.split()[0]]
    return count


def quiet(target: Target, report: Report, ledger: books.Books, name: str, alert: str) -> int:
    """The alert must be new, and so must its mail. Returns the number of earlier mails."""
    rounds = monitoring("rounds")
    ended = wait_until(lambda: alert not in rounds.firing(target) and told(ledger, alert, "FIRING") == told(ledger, alert, "RESOLVED"), QUIET_SECONDS, 5)
    report.add(name, f"{alert} does not fire before", ended)
    return told(ledger, alert, "FIRING")


def alarmed(target: Target, report: Report, ledger: books.Books, name: str, alert: str, started: float, before: int) -> None:
    fired = wait_until(lambda: alert in monitoring("rounds").firing(target), ALERT_SECONDS, 5)
    report.add(name, f"{alert} fires", fired, f"after {time.monotonic() - started:.0f} s")
    report.add(name, "its mail arrives", wait_until(lambda: told(ledger, alert, "FIRING") > before, 90, 5))


def rehearse(rehearsal: Rehearsal, name: str, release: Release, *, alerts: bool) -> None:
    target, report, commits, shoppers = rehearsal.target, rehearsal.report, rehearsal.commits, rehearsal.shoppers
    earlier = quiet(target, report, rehearsal.books, name, release.alert) if alerts else 0
    mails, work, started = rehearsal.books.mails(), Work(target), time.monotonic()
    commits.offer(edited(commits, name, release))
    applications.refresh(target, unblock.NAME)

    def shows() -> bool:
        return release.word in target.kubectl("-n", SPACE, "get", "pods", "-l", f"{COMPONENT}={release.part}", "--no-headers").stdout

    report.add(name, "the problem shows", wait_until(shows, 300, 1), f"after {time.monotonic() - started:.0f} s")
    work.ask_for_mails(shoppers)
    if alerts:
        alarmed(target, report, rehearsal.books, name, release.alert, started, earlier)

    def publish(revert: str) -> None:
        if release.word == unblock.MISSING:  # otherwise Argo CD reads the revert only after 10 minutes
            commits.offer(revert)
            unblock.unblock(target)
        commits.publish(revert)

    rehearsal.back(name, publish)
    rehearsal.saw(name, started, PAUSE)
    work.finish()
    books.prove_mails(rehearsal.books, report, name, mails, work.accepted, work.unclear, 120)


def free(target: Target, commits: Commits) -> None:
    """When it stops early. Argo CD may still wait for the image that does not exist, and would read the way back only after 10 minutes."""
    commits.offer(commits.base)
    with contextlib.suppress(Refused):  # it does not wait for one
        unblock.unblock(target)


def prove(target: Target, old: Source, report: Report, *, alerts: bool) -> None:
    if old.url != LOCAL_REPOSITORY:
        raise Refused("the rehearsal changes what is deployed, so it needs a test source: deploy --local REF")
    if alerts and not monitoring("stack").exists(target, "prometheus"):
        raise Refused("nobody would be told: run scripts/cluster.sh monitoring up first, or use --without-alerts")
    if found := verify.problems(target, old):
        raise Refused(f"start from a healthy shop, scripts/cluster.sh deploy --local REF: {'; '.join(found[:3])}")
    if not alerts:
        report.measurements["alerts"] = "NOT CHECKED: the monitoring did not run"
    with stops.safely(Commits(target, old.commit)) as commits:
        rehearsal = Rehearsal(target, report, old, commits)
        with rehearsal.shoppers as shoppers:
            try:
                for name, release in releases(tag_at(old.commit)).items():
                    rehearse(rehearsal, name, release, alerts=alerts)
            except BaseException:  # a signal too
                free(target, commits)
                raise
        rehearsal.books.prove(report, "bad releases", shoppers.attempts, [person.customer.email for person in shoppers.people])
