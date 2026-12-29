"""Failures of the running shop while customers order (SHOP-091). The problems, their alerts and their mails are those of the
monitoring proofs (SHOP-089, scripts/monitoring); here come the customers, a hard end instead of a polite stop, the interrupted
work of the worker, and the comparison of what customers were told with what is stored."""

from __future__ import annotations

import importlib
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from typing import Any

from cluster_proofs import deploy, outages, security
from cluster_proofs.core import NAMESPACE, Report, Target
from cluster_proofs.sampler import Sampler
from gitops.source import Refused

from . import books, stops
from .shoppers import Shoppers
from .work import Work

ORDER_SECONDS = 60.0  # as in cluster_proofs.outages, measured from the moment the cause ends
FINE = frozenset({200, 201})
PROCESSES = {"backend": ("-f", "^python -m app$"), "worker": ("-f", "^python -m app.worker$"), "frontend": ("-f", "^node |^next-server"),
             "postgres": ("-x", "postgres"), "redis": ("-x", "redis-server")}  # fmt: skip


@dataclass(frozen=True)
class Failure:
    answers: frozenset[int]  # what customers may get while it lasts; 0: no answer
    crash: str = ""  # this part ends without a chance to finish anything, then it stays away
    work: str = ""  # what the worker is doing then
    effects: float = 120  # seconds until everything that waited is done

    @property
    def blocks(self) -> bool:
        return not self.answers & FINE


# The names are those of monitoring.causes.CAUSES; `backend away` and `failed import` are defined below. Two with the same alert
# (`DependencyDown`, `TargetDown`) are far apart: Alertmanager writes the next mail of one name only 5 minutes after the last.
FAILURES = {
    "storefront away": Failure(frozenset({0}), "frontend"),
    "Redis away": Failure(frozenset({503}), "redis"),
    "worker away": Failure(FINE, "worker", "import", 300),  # its lease of 60 s ends first, then 5,000 rows and 150 mails
    "failed import": Failure(FINE, work="failing import", effects=300),
    "broken assistant": Failure(FINE | {502}),  # restarts the API: a POST may meet the pod that is stopping
    "database away": Failure(frozenset({503}), "postgres"),
    "backend away": Failure(frozenset({502}), "backend"),
}
WATCHED = "monitoring away"  # the last one: nobody watches the shop, and it goes on


def monitoring(module: str) -> Any:
    try:
        return importlib.import_module(f"monitoring.{module}")
    except ModuleNotFoundError:
        raise Refused("this rehearsal needs the monitoring (SHOP-089): scripts/monitoring does not exist here") from None


@contextmanager
def failing_import(target: Target, work: Work) -> Iterator[None]:
    """The import loses the right to add products while it works, so all its attempts fail. Staff repeat it afterwards."""
    causes = monitoring("causes")
    with causes.without(target, "INSERT", "products"):
        yield
    causes.sql(target, "UPDATE jobs SET dead_lettered_at = dead_lettered_at - interval '2 hours' WHERE dead_lettered_at IS NOT NULL")
    assert work.running
    work.running.repeat()


def cause(name: str, work: Work) -> Any:
    causes = monitoring("causes")
    if name == "backend away":
        return causes.Cause(("TargetDown job=api",), lambda t: causes.scaled_down(t, "deployment/backend"), 240)
    if name == "failed import":  # five attempts, 75 s apart in all
        return causes.Cause(("ImportFailed", "DeadLettersGrowing"), lambda t: failing_import(t, work), 420)
    return causes.CAUSES[name]


class Rehearsal:
    def __init__(self, target: Target, report: Report, staff: tuple[str, str]) -> None:
        self.target, self.report, self.staff = target, report, staff
        self.books = books.Books(target, NAMESPACE)
        self.shoppers = Shoppers(target, report, self.books.products)

    @contextmanager
    def during(self, name: str, inner: Callable[[Target], Any], work: Work) -> Iterator[None]:
        """The cause as monitoring.rounds runs it, with customers before, meanwhile and afterwards."""
        failure, before = FAILURES[name], self.books.mails()
        with self.shoppers as shoppers:
            self.report.add(name, "customers order before", shoppers.everyone_ordered(time.monotonic(), 60) is not None)
            work.start(failure.work, self.books, self.staff)
            hit = outages.processes(self.target, failure.crash, *PROCESSES[failure.crash]) if failure.crash else []
            shoppers.lose_answers()
            with ExitStack() as problem:
                if hit:
                    outages.signal(self.target, "KILL", hit)
                problem.enter_context(inner(self.target))
                started = time.monotonic()
                work.ask_for_mails(shoppers)
                yield
                ended = time.monotonic()
                with Sampler(self.target) as used:
                    problem.close()
                    seconds = shoppers.everyone_ordered(ended, 180)
            seen = shoppers.seen(started + 10, ended)  # the old pod still answers for some seconds
            work.finish()
        self.judge(name, failure, seen, seconds, used)
        books.prove_mails(self.books, self.report, name, before, work.accepted, work.unclear, failure.effects)
        if work.running:
            work.running.prove(self.report, name, failure.effects)
        self.report.measurements[f"{name}: seconds until all work was done"] = round(time.monotonic() - ended, 1)

    def judge(self, name: str, failure: Failure, seen: Any, seconds: float | None, used: Sampler) -> None:
        good = bool(seen) and set(seen) <= failure.answers
        self.report.add(name, f"customers see {'only the error' if failure.blocks else 'a working shop'}", good, str(dict(seen)))
        self.report.add(name, f"customers order again within {ORDER_SECONDS:.0f} s", seconds is not None and seconds <= ORDER_SECONDS, f"after {seconds} s")
        self.report.measurements[f"{name}: resources during recovery"] = used.summary()


def run(target: Target, report: Report, names: list[str], staff: tuple[str, str]) -> None:
    rounds, rehearsal, waiting = monitoring("rounds"), Rehearsal(target, report, staff), list[Any]()
    for name in names:
        work = Work(target)
        found = cause(name, work)
        wrapped = replace(found, run=lambda t, n=name, f=found, w=work: rehearsal.during(n, f.run, w))
        try:
            rounds.run(target, report, {name: wrapped}, waiting)
        except (RuntimeError, subprocess.SubprocessError) as error:  # the others say something all the same
            report.add(name, "ran to its end", False, str(error))
        people = rehearsal.shoppers
        rehearsal.books.prove(report, name, people.attempts, [person.customer.email for person in people.people])
    rounds.settle(target, report, waiting)


def prove(target: Target, names: list[str], report: Report, *, keep: bool) -> None:
    stack, proofs = monitoring("stack"), monitoring("proofs")
    if stack.exists(target, "prometheus"):
        raise Refused("the monitoring is installed for the shop: run monitoring down first; the rehearsal installs its own")
    deploy.remove(target)
    try:
        deploy.install(target, report)
        staff = security.prove_mfa(target, report)
        stack.up(target, application=NAMESPACE)
        if chosen := [name for name in names or FAILURES if name != WATCHED]:
            run(target, report, chosen, staff)
        if not names or WATCHED in names:
            without_monitoring(target, report, proofs)
    finally:
        stops.ignore()
        if not keep:
            stack.down(target)
            deploy.remove(target)


def without_monitoring(target: Target, report: Report, proofs: Any) -> None:
    name, ledger = WATCHED, books.Books(target, NAMESPACE)
    with Shoppers(target, report, ledger.products) as shoppers:
        shoppers.lose_answers()
        started = time.monotonic()
        proofs.prove_heartbeat(target, report)
        report.add(name, "customers order meanwhile", shoppers.everyone_ordered(started, 60) is not None)
        seen = shoppers.seen(started, time.monotonic())
    report.add(name, "customers see a working shop", set(seen) <= FINE, str(dict(seen)))
    ledger.prove(report, name, shoppers.attempts, [person.customer.email for person in shoppers.people])
