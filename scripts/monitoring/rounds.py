"""The order of the live proofs (SHOP-089). Causes that do not disturb each other run in the same round, and a round does not
wait for every old alert: only for those with the same name, and for those that silence, or are silenced by, one of its own.
Who silences whom is read from the settings of Alertmanager. Every mail about a problem must belong to a cause of the round."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any, cast

from cluster_proofs.core import NAMESPACE, Report, Target, wait_until

from . import manifests, stack
from .causes import NO_MAIL, Cause

PROOF = "alerts"
MAIL_SECONDS = 60  # Alertmanager waits 30 s for more alerts of the same group
END_SECONDS = 1500  # 15 minutes looking back, 5 until the next mail of the same group, and a margin (dead letters: causes.py)
LABELS = ("area", "dependency", "job", "component", "container", "source", "provider", "state")
ROUNDS: tuple[tuple[str, ...], ...] = (  # their order: the shortest found with estimated times (docs/MONITORING.md section 6)
    ("mail catcher away",),  # alone: without mail nothing else can be checked
    ("hanging API",),
    ("failed migration", "missing numbers", "restarted worker", "failing catalog"),  # the first ends last: its update waits for all pods
    ("broken assistant", "missed schedule", "failed import", "too many connections"),  # the first restarts the API: before the others
    ("no sign of life", "storefront away"),  # nobody visits the shop meanwhile
    ("worker away", "slow catalog"),
    ("Watchdog away", "full pool", "Redis away"),
    ("database away",),  # alone: it silences nearly everything
)


@dataclass
class Open:
    """A cause that is over, while its alerts may still fire."""

    name: str
    cause: Cause
    started: float
    ends: Counter[str]  # mails about an end that were there before


def base(alert: str) -> str:
    return alert.split()[0]


def firing(target: Target) -> set[str]:
    """Names, and names with each label that tells two of them apart: `HighLatency`, `HighLatency area=catalog`."""
    found = [r["metric"] for r in stack.query(target, 'ALERTS{alertstate="firing"}') if r["metric"]["alertname"] != stack.HEARTBEAT]
    return {m["alertname"] for m in found} | {f"{m['alertname']} {label}={m[label]}" for m in found for label in LABELS if label in m}


def subjects(target: Target) -> list[str]:
    """The newest first."""
    run = target.kubectl("-n", NAMESPACE, "exec", "deployment/mailpit", "--", "wget", "-qO-",
                         "http://127.0.0.1:8025/api/v1/messages?limit=500", check=False)  # fmt: skip
    found = json.loads(run.stdout)["messages"] if run.returncode == 0 else []
    return [message["Subject"] for message in found if message["Subject"].startswith("[")]


def about(mails: Iterable[str], word: str) -> Counter[str]:
    """Alert names in subjects such as `[FIRING:1] DependencyDown (database critical)`, and how often."""
    found = Counter(base(subject.split("] ", 1)[1]) for subject in mails if subject.startswith(f"[{word}"))
    found.pop(stack.HEARTBEAT, None)
    return found


def silences() -> list[list[dict[str, str]]]:
    """For each rule: what the alert that silences, and the one that is silenced, must look like (label -> pattern)."""
    text = (manifests.FOLDER / "alertmanager" / "alertmanager.yml").read_text(encoding="utf-8").split("inhibit_rules:")[1]
    sides = [dict(re.findall(r'(\w+) =~? "?([\w|]*)', side)) for side in re.findall(r"(?:source|target)_matchers: \[(.*)\]", text)]
    return [sides[i : i + 2] for i in range(0, len(sides), 2)]


def fits(alert: str, wanted: dict[str, str]) -> bool:
    """A label that the name of the alert here does not tell counts as fitting: rather too much waiting than too little."""
    known = {"alertname": base(alert)} | dict(part.split("=") for part in alert.split()[1:])
    return all(re.fullmatch(pattern, known[label]) for label, pattern in wanted.items() if label in known)


def related(one: str, other: str) -> bool:
    if base(one) == base(other):
        return True
    return any((fits(one, source) and fits(other, target)) or (fits(other, source) and fits(one, target)) for source, target in silences())


def settle(target: Target, report: Report, waiting: list[Open], before: Iterable[str] | None = None) -> None:
    """Waits until the alerts that would disturb these (None: all) have ended and their mails about it are there."""
    disturbed = None if before is None else list(before)
    for item in [i for i in waiting if disturbed is None or any(related(old, new) for old in i.cause.alerts for new in disturbed)]:
        waiting.remove(item)
        ended = wait_until(lambda item=item: not set(item.cause.alerts) & firing(target), END_SECONDS, 10)  # type: ignore[misc]
        report.add(PROOF, f"{item.name}: the alert ends", ended, f"at most {time.monotonic() - item.started:.0f} s after the start")
        if item.cause.mails != NO_MAIL:
            wanted = item.ends + Counter(base(alert) for alert in item.cause.writes())
            solved = wait_until(lambda wanted=wanted: wanted <= about(subjects(target), "RESOLVED"), 420, 10)  # type: ignore[misc]
            report.add(PROOF, f"{item.name}: the mail about the end arrives", solved)


def run(target: Target, report: Report, causes: dict[str, Cause], waiting: list[Open]) -> None:
    own = {base(alert) for cause in causes.values() for alert in cause.alerts}
    writes = [alert for cause in causes.values() for alert in cause.writes()]
    silent = any(cause.mails == NO_MAIL for cause in causes.values())
    settle(target, report, waiting, None if silent else [*writes, *own])
    title = " + ".join(causes)
    early = own & firing(target)
    if not report.add(PROOF, f"{title}: none of these alerts before", not early, ", ".join(sorted(early))):
        return
    late = {base(alert) for item in waiting if item.cause.mails == NO_MAIL for alert in item.cause.alerts}  # Alertmanager tries again
    mails = subjects(target)
    before, ends = len(mails), about(mails, "RESOLVED")
    starts: dict[str, float] = {}
    seen: dict[str, float] = {}

    def all_fired() -> bool:
        for alert in firing(target):
            seen.setdefault(alert, time.monotonic())
        return all(alert in seen for cause in causes.values() for alert in cause.alerts)

    with ExitStack() as running:
        for name, cause in causes.items():
            running.enter_context(cast(Any, cause.run(target)))
            starts[name] = time.monotonic()
        wait_until(all_fired, max(cause.seconds for cause in causes.values()), 5)
        for name, cause in causes.items():
            after = {alert: round(seen[alert] - starts[name]) for alert in cause.alerts if alert in seen}
            good = len(after) == len(cause.alerts) and max(after.values()) <= cause.seconds
            report.add(PROOF, f"{name}: {', '.join(cause.alerts)} fires", good, f"seconds: {after}; all: {sorted(seen)}")
        time.sleep(MAIL_SECONDS)
        mails = subjects(target)
    waiting += [Open(name, cause, starts[name], ends) for name, cause in causes.items()]
    if not silent:
        new = mails[: len(mails) - before]
        told = Counter({name: count for name, count in about(new, "FIRING").items() if name not in late})
        report.add(PROOF, f"{title}: one mail for each expected alert and no other", told == Counter(map(base, writes)), "; ".join(new))
