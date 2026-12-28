"""A database that is away or silent, and a worker that hangs (SHOP-086, ARCHITECTURE 12.5)."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from functools import partial
from typing import Any

from .browser import Browser, Customer
from .core import COMPONENT, NAMESPACE, Report, Target, wait_until
from .recovery import POSTGRES, ready
from .rotation import mails, settled, works

PROOF = "outage"
AWAY_SECONDS = 330  # longer than 5 minutes
SILENT_SECONDS = 25  # the liveness check of PostgreSQL would restart it after about 60 s
ANSWER_SECONDS = 8.0  # silence.py: 6 s, and the way through the storefront
RECOVERY_SECONDS = 60.0
STUCK_SECONDS = 200  # 60 s until the file is old, 3 checks 15 s apart, 40 s to stop, and a margin
PRODUCTS = "/api/v1/products?page_size=1"


def pod(target: Target, component: str) -> dict[str, Any]:
    """The one that runs; after an update the old pod may still be stopping."""
    found: list[dict[str, Any]] = target.get("pods", "-l", f"{COMPONENT}={component}")["items"]
    return next(p for p in found if "deletionTimestamp" not in p["metadata"])


def restarts(target: Target, component: str) -> tuple[str, int]:
    """The pod and how often its container was restarted; both must stay the same."""
    found = pod(target, component)
    return found["metadata"]["name"], found["status"]["containerStatuses"][0]["restartCount"]


def ask(target: Target) -> tuple[int, float]:
    """One request of a visitor who opens a new page: status (0: no answer) and seconds."""
    started = time.monotonic()
    return Browser(target).call("GET", PRODUCTS)[0], round(time.monotonic() - started, 1)


def watch(target: Target, seconds: float, pause: float) -> list[tuple[int, float]]:
    answers, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        answers.append(ask(target))
        time.sleep(pause)
    return answers


def refused_in_time(report: Report, what: str, answers: list[tuple[int, float]]) -> None:
    slowest = max(seconds for _, seconds in answers)
    good = {status for status, _ in answers} == {503} and slowest <= ANSWER_SECONDS
    report.add(PROOF, f"{what}: the storefront answers 503 in time", good,
               f"{len(answers)} requests, statuses {sorted({s for s, _ in answers})}, slowest {slowest} s")  # fmt: skip


def recovery(target: Target) -> dict[str, float]:
    """Seconds until products are back and until the worker is ready."""
    started, seconds = time.monotonic(), {}
    signs: dict[str, Callable[[], bool]] = {
        "products": lambda: ask(target)[0] == 200, "worker": partial(ready, target, "worker")}  # fmt: skip
    for name, back in signs.items():
        wait_until(back, 180, 0.5)
        seconds[name] = round(time.monotonic() - started, 1)
    return seconds


def works_again(target: Target, report: Report, what: str, customer: Customer, back: dict[str, float]) -> None:
    report.measurements[f"{what}: seconds to recover"] = back
    report.add(PROOF, f"{what}: products and worker are back within {RECOVERY_SECONDS:.0f} s", max(back.values()) <= RECOVERY_SECONDS, str(back))
    report.add(PROOF, f"{what}: the shop works again", *works(target, customer))
    sent = mails(target).get("sent", 0)
    accepted = customer.ask_for_reset()
    report.add(PROOF, f"{what}: the worker sends mail again", settled(target, sent + 1), f"request HTTP {accepted}")


def prove_away(target: Target, report: Report, customer: Customer) -> None:
    before = {name: restarts(target, name) for name in ("worker", "backend", "frontend")}
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=0")
    target.kubectl("-n", NAMESPACE, "wait", "--for=delete", "pod/postgres-0", "--timeout=90s")
    started = time.monotonic()
    refused_in_time(report, "database away", watch(target, AWAY_SECONDS, 5))
    report.add(PROOF, "database away: the worker is reported as not ready", not ready(target, "worker"))
    away = time.monotonic() - started
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=1")
    back = recovery(target)
    after = {name: restarts(target, name) for name in before}
    report.add(PROOF, "database away: no pod was restarted", after == before,
               f"{away:.0f} s away, worker restarts {after['worker'][1] - before['worker'][1]}")  # fmt: skip
    works_again(target, report, "database away", customer, back)


def processes(target: Target, component: str, *patterns: str) -> list[str]:
    """Processes in the container of the proof pod. The node also lists those of every other namespace."""
    container = pod(target, component)["status"]["containerStatuses"][0].get("containerID", "").rsplit("/", 1)[-1]
    if not re.fullmatch(r"[0-9a-f]{64}", container):  # an empty name would match every process
        raise RuntimeError(f"{component}: no running container")
    listed = target.node_exec("sh", "-c", 'grep -ls -- "$1" /proc/[0-9]*/cgroup || true', "sh", container).split()
    inside = {path.split("/")[2] for path in listed}
    found = [number for number in target.node_exec("pgrep", *patterns).split() if number in inside]
    if not found:
        raise RuntimeError(f"{component}: no process {patterns[-1]} in its container")
    return found


def signal(target: Target, name: str, numbers: list[str]) -> None:
    """One that has ended meanwhile is no error; the proof itself shows whether the signal had its effect."""
    target.node_exec("sh", "-c", 'kill "$@" 2>/dev/null || true', "sh", f"-{name}", *numbers)


def prove_silent(target: Target, report: Report, customer: Customer) -> None:
    """Every process of PostgreSQL is paused: its port still accepts connections, but nothing answers."""
    before = {name: restarts(target, name) for name in ("worker", "backend", "postgres")}
    paused = processes(target, "postgres", "-x", "postgres")
    try:
        signal(target, "STOP", paused)
        answers = watch(target, SILENT_SECONDS, 0.5)
    finally:
        signal(target, "CONT", paused)
    back = recovery(target)
    refused_in_time(report, f"database silent ({len(paused)} processes paused)", answers)
    after = {name: restarts(target, name) for name in before}
    report.add(PROOF, "database silent: nothing was restarted", after == before, str(sorted(after.values())))
    works_again(target, report, "database silent", customer, back)


def prove_stuck_worker(target: Target, report: Report, customer: Customer) -> None:
    """The worker process is paused, so neither of its loops goes round and it does not react to a polite stop."""
    name, count = restarts(target, "worker")
    started = time.monotonic()
    paused = processes(target, "worker", "-f", "^python -m app.worker$")
    signal(target, "STOP", paused)
    restarted = wait_until(lambda: restarts(target, "worker") == (name, count + 1), STUCK_SECONDS)
    seconds = round(time.monotonic() - started)
    report.measurements["stuck worker: seconds until restarted"] = seconds
    report.add(PROOF, "a stuck worker is restarted by its liveness check", len(paused) == 1 and restarted, f"after {seconds} s")
    events = target.get("events", "--field-selector", f"involvedObject.name={name},reason=Killing")["items"]
    report.add(PROOF, "the reason is the liveness check", any("liveness" in event["message"] for event in events))
    works_again(target, report, "stuck worker", customer, recovery(target))


def prove(target: Target, report: Report, customer: Customer) -> None:
    prove_silent(target, report, customer)
    prove_stuck_worker(target, report, customer)
    prove_away(target, report, customer)
