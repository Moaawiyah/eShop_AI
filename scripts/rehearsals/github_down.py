"""GitHub cannot be reached and a release has to go (docs/GITOPS.md section 5): the older commit comes from this computer, and
afterwards the newer one again, while customers order. It runs the same commands as a person would."""

from __future__ import annotations

import os
import signal
import subprocess
import time

from cluster_proofs.core import REPO, Report, Target
from gitops import verify
from gitops.source import LOCAL_REPOSITORY, Refused, Source, tag_at

from . import books, stops
from .rollback import SPACE
from .shoppers import Shoppers

NAME = "GitHub away"


def argocd(target: Target, *args: str) -> bool:
    command = [str(REPO / "scripts" / "cluster.sh"), "argocd", *args]
    env = os.environ | {"ESHOP_CLUSTER_NAME": target.cluster, "ESHOP_CLUSTER_PORT": str(target.port)}
    with subprocess.Popen(command, env=env, start_new_session=True) as run:
        try:
            return run.wait() == 0
        except BaseException:  # a signal: the way back must not run beside this
            end(run)
            raise


def end(run: subprocess.Popen[bytes], patience: float = 10) -> None:
    """The script and everything it started: they are one process group. Returns when none of them runs any more."""
    deadline = time.monotonic() + patience
    number = signal.SIGTERM
    while True:
        run.poll()  # otherwise its own end is never noticed
        try:
            os.killpg(run.pid, number)
        except (ProcessLookupError, PermissionError):  # macOS says the second when only ended ones are left
            return
        if time.monotonic() > deadline:
            number = signal.SIGKILL
        time.sleep(0.2)


def change(target: Target, report: Report, crowd: Shoppers, name: str, commit: str) -> None:
    started = time.monotonic()
    installed = argocd(target, "install", "--local", commit)
    clean = argocd(target, "verify", "--wait", "120", "--local", commit)
    report.measurements[f"{NAME}, {name}: seconds until verify is clean"] = seconds = round(time.monotonic() - started, 1)
    report.add(NAME, f"{name}: install and verify", installed and clean, f"{seconds} s")
    report.add(NAME, f"{name}: customers order", crowd.everyone_ordered(time.monotonic(), 90) is not None, str(dict(crowd.seen(started, time.monotonic()))))


def prove(target: Target, old: Source, current: Source, report: Report) -> None:
    if old.url != LOCAL_REPOSITORY or tag_at(old.commit) == tag_at(current.commit):
        raise Refused("this needs two local commits that name different images")
    if found := verify.problems(target, current):
        raise Refused(f"start with the newer commit, scripts/cluster.sh deploy --local REF: {'; '.join(found[:3])}")
    ledger = books.Books(target, SPACE)
    with Shoppers(target, report, ledger.products) as crowd:
        report.add(NAME, "customers order before", crowd.everyone_ordered(time.monotonic(), 60) is not None)
        try:
            change(target, report, crowd, "to the older commit", old.commit)
        finally:
            stops.ignore()
            change(target, report, crowd, "back to the newer one", current.commit)
    ledger.prove(report, NAME, crowd.attempts, [person.customer.email for person in crowd.people])
