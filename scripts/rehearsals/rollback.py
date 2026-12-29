"""A release and its rollback through Argo CD, as docs/GITOPS.md section 5 describes it (SHOP-091, AC-053): two commits of
this repository with different images and a migration between them, while customers order. The older commit is deployed at the
start and again at the end; the database keeps the newer migration. Releases that go wrong are in bad_releases.py."""

from __future__ import annotations

import time
from collections.abc import Callable
from itertools import pairwise

from cluster_proofs.changes import psql
from cluster_proofs.core import Report, Target
from cluster_proofs.sampler import Sampler
from gitops import deployed, images, verify
from gitops.proofs.commits import Commits
from gitops.source import LOCAL_REPOSITORY, Refused, Source, tag_at

from . import books, stops
from .shoppers import Shoppers
from .work import Work

SPACE = "eshop"
LIMIT = 900  # AC-053: 15 minutes
POLL = 180  # Argo CD looks into Git every three minutes; the rehearsal does not wait for that, so it is added
# The way before that, on GitHub. Not measured here. The checks are real runs of 2026-12-26 to 28 (workflow CI; the others are faster):
REVERT = 120  # an assumption: decide, "Revert", open the pull request, and later merge it
CHECKS = 461  # no application code, such as a tag alone: 7.7 minutes in the real rollback of 2026-12-29 (pull request #202); 4.9 and 6.0 before
ALL_CHECKS = 780  # with application code: 8.7 to 13.0 minutes since 2026-12-26 (the slowest successes: runs 52045415130 and 52016858544)
PAUSE = 60.0  # the longest time without any order, when the release also restarts Redis: everyone is signed out then


def migration(target: Target) -> str:
    return psql(target, "select version_num from alembic_version", SPACE)


class Rehearsal:
    def __init__(self, target: Target, report: Report, old: Source, commits: Commits) -> None:
        self.target, self.report, self.old, self.commits = target, report, old, commits
        self.books = books.Books(target, SPACE)
        self.shoppers = Shoppers(target, report, self.books.products)

    def saw(self, name: str, started: float, limit: float) -> None:
        """The longest time in which no customer at all was told an order."""
        now = time.monotonic()
        times = sorted([started, now, *(a.told_at for a in self.shoppers.attempts if started < a.told_at < now)])
        pause = round(max(b - a for a, b in pairwise(times)), 1)
        self.report.add(name, f"no pause between orders is longer than {limit:.0f} s", pause <= limit,
                        f"{pause} s; answers {dict(self.shoppers.seen(started, now))}")  # fmt: skip

    def back(self, name: str, publish: Callable[[str], None]) -> None:
        """From the merged revert until the older version runs and every customer has ordered from it."""
        revert, started = self.commits.revert(), time.monotonic()
        with Sampler(self.target) as used:
            publish(revert)
            ordered = self.shoppers.everyone_ordered(time.monotonic(), 120)
        tag = tag_at(self.old.commit)
        found = [text for part in ("backend", "worker", "frontend") for text in verify.pod_problems(self.target, part, tag)]
        different = deployed.problems(self.target, self.old)  # Argo CD says "Synced" also when a field was added
        seconds = round(time.monotonic() - started, 1)
        whole = {"a revert of the tag alone": REVERT + CHECKS + POLL + seconds, "a revert with application code": REVERT + ALL_CHECKS + POLL + seconds}
        self.report.measurements[f"{name}: seconds of the rollback in the cluster"] = seconds
        self.report.measurements[f"{name}: seconds of the whole way"] = whole | {
            "of these not measured here": f"GitHub, from other runs and an assumption; and up to {POLL} s until Argo CD looks into Git"}  # fmt: skip
        self.report.measurements[f"{name}: resources during the rollback"] = used.summary()
        self.report.add(name, f"the older version runs again within {LIMIT // 60} minutes of the decision (revert of the tag alone)", not found and ordered is not None
                        and whole["a revert of the tag alone"] <= LIMIT, "; ".join(found[:3]) or f"{seconds} s here; whole way {whole}")  # fmt: skip
        self.report.add(name, "every object has the content of the older version again", not different, "; ".join(different[:3]))

    def release(self, new: str) -> None:
        """Forward and back between two real commits."""
        name, first, started = "rollback", migration(self.target), time.monotonic()
        work, mails = Work(self.target), self.books.mails()
        self.commits.git("checkout", "--quiet", "--detach", new)
        self.commits.publish(new)
        second = migration(self.target)
        self.report.measurements["release: seconds"] = round(time.monotonic() - started, 1)
        self.report.add(name, "the release brought a migration", first < second, f"{first}, then {second}")
        self.report.add(name, "customers order from the newer version", self.shoppers.everyone_ordered(time.monotonic(), 60) is not None)
        work.ask_for_mails(self.shoppers)
        between = [(p, a.number) for p in self.shoppers.people for a in list(p.attempts) if a.told]
        self.back(name, self.commits.publish)
        work.ask_for_mails(self.shoppers)
        work.finish()
        self.report.add(name, "the database keeps the newer migration", migration(self.target) == second, second)
        self.saw(name, started, PAUSE)
        books.prove_mails(self.books, self.report, name, mails, work.accepted, work.unclear, 120)
        self.between = between

    def readable(self) -> None:
        """After the threads have ended: they use the same browsers."""
        answers = [person.ask("GET", f"/api/v1/orders/{number}", None) for person, number in self.between]
        good = bool(answers) and all(status == 200 and answer.get("order_number") == number
                                     for (status, answer), (_, number) in zip(answers, self.between, strict=True))  # fmt: skip
        self.report.add("rollback", "the older version shows the orders placed before it", good, f"{len(answers)} orders")


def prove(target: Target, old: Source, new: str, report: Report) -> None:
    if old.url != LOCAL_REPOSITORY:
        raise Refused("the rehearsal changes what is deployed, so it needs a test source: deploy --local REF")
    if tag_at(old.commit) == tag_at(new):
        raise Refused("both commits name the same images, so this would not be a rollback")
    for commit in (old.commit, new):
        images.check_tag(target, tag_at(commit))
    if found := verify.problems(target, old):
        raise Refused(f"start with the older commit, scripts/cluster.sh deploy --local REF: {'; '.join(found[:3])}")
    with stops.safely(Commits(target, old.commit)) as commits:
        rehearsal = Rehearsal(target, report, old, commits)
        with rehearsal.shoppers as shoppers:
            report.add("rollback", "customers order before", shoppers.everyone_ordered(time.monotonic(), 60) is not None)
            rehearsal.release(new)
        rehearsal.readable()
        rehearsal.books.prove(report, "rollback", shoppers.attempts, [person.customer.email for person in shoppers.people])
