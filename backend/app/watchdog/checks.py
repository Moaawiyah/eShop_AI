"""What the answers of one round mean (SHOP-090). Pure functions; thresholds from the settings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.core.settings_watchdog import WatchdogSettings
from app.platform.gatekeeper import BudgetReading
from app.platform.jobs import SCHEDULE_GRACE
from app.watchdog.probes import Answer, JobReading
from app.watchdog.states import OK, State, Verdict

FROM_JOBS = ("worker", "queue", "jobs", "dead_letters", "schedules")


@dataclass(frozen=True, slots=True)
class Round:
    database: Answer[bool]
    jobs: Answer[JobReading]
    redis: Answer[bool]
    budgets: Answer[list[BudgetReading]]
    api: Answer[bool]


def judge(found: Round, limits: WatchdogSettings, uptime: float) -> dict[str, Verdict]:
    """One verdict for each component of `catalog.WATCHDOG_STATE`. `uptime`: the Watchdog's own."""
    return {
        "database": _reachable(found.database, limits),
        "redis": _reachable(found.redis, limits),
        "api": _reachable(found.api, limits),
        "gatekeeper": _budgets(found.budgets, limits),
        **_job_system(found.jobs, limits, uptime),
    }


def _reachable(answer: Answer[bool], limits: WatchdogSettings) -> Verdict:
    if answer.error is not None:
        return Verdict(State.FAILED, answer.error)
    if not answer.value:
        return Verdict(State.FAILED, "not_ready")
    if answer.seconds > limits.watchdog_slow_seconds:
        return Verdict(State.DEGRADED, "slow")
    return OK


def _budgets(answer: Answer[list[BudgetReading]], limits: WatchdogSettings) -> Verdict:
    if answer.value is None:
        return Verdict(State.UNKNOWN, answer.error or "")
    share = limits.watchdog_budget_percent
    if any(item.limit > 0 and item.used * 100 >= item.limit * share for item in answer.value):
        return Verdict(State.DEGRADED, "budget_almost_used")
    return OK


def _job_system(
    answer: Answer[JobReading], limits: WatchdogSettings, uptime: float
) -> dict[str, Verdict]:
    reading = answer.value
    if reading is None:
        return dict.fromkeys(FROM_JOBS, Verdict(State.UNKNOWN, answer.error or ""))
    signals = reading.signals
    return {
        "worker": _worker(reading, limits, uptime),
        "queue": _queue(reading, limits),
        "jobs": _degraded_if(signals.retrying >= limits.watchdog_retrying_jobs, "retrying"),
        "dead_letters": _degraded_if(
            signals.new_dead_letters >= limits.watchdog_new_dead_letters, "new_dead_letters"
        ),
        "schedules": _schedules(reading),
    }


def _degraded_if(found: bool, reason: str) -> Verdict:
    return Verdict(State.DEGRADED, reason) if found else OK


def _worker(reading: JobReading, limits: WatchdogSettings, uptime: float) -> Verdict:
    """The beat is a hint: the application's role can write it. It counts together with the queue.

    A beat without movement while a job waits is no proof of life, and movement without a beat is
    no proof of death."""
    signals, silent = reading.signals, limits.watchdog_worker_silent_seconds
    beats = signals.fresh_workers > 0
    moves = signals.leased > 0 or _younger(signals.last_activity_at, reading.at, silent)
    if beats:
        stuck = not moves and waited(reading) > limits.watchdog_queue_wait_seconds
        if stuck:
            return Verdict(State.FAILED, "queue_does_not_move")
        return _degraded_if(signals.stale_workers > 0, "a_worker_is_silent")
    if moves:
        return Verdict(State.DEGRADED, "works_without_beat")
    if uptime < limits.watchdog_worker_start_seconds:
        return Verdict(State.UNKNOWN, "may_be_starting")
    return Verdict(State.FAILED, "no_beat" if signals.last_beat_at else "never_started")


def _schedules(reading: JobReading) -> Verdict:
    known = overdue(reading)
    if any(known.values()):
        return Verdict(State.DEGRADED, "overdue")
    if len(known) < len(reading.stats.overdue):
        return Verdict(State.UNKNOWN, "never_ran")
    return OK


def overdue(reading: JobReading) -> dict[str, bool]:
    """Without the schedules that never ran and that no worker has had the time to start yet: they
    are neither late nor fine."""
    started = reading.signals.newest_start_at
    had_time = started is not None and reading.at - started > SCHEDULE_GRACE
    return {
        name: late
        for name, late in reading.stats.overdue.items()
        if had_time or name in reading.signals.fired_schedules
    }


def _queue(reading: JobReading, limits: WatchdogSettings) -> Verdict:
    if waited(reading) > limits.watchdog_queue_wait_seconds:
        return Verdict(State.DEGRADED, "waits_too_long")
    return _degraded_if(reading.stats.due > limits.watchdog_queue_depth, "too_many_due")


def waited(reading: JobReading) -> float:
    """Seconds the oldest due job has waited."""
    oldest = reading.signals.oldest_due_at
    return 0.0 if oldest is None else max(0.0, (reading.at - oldest).total_seconds())


def _younger(moment: datetime | None, now: datetime, seconds: float) -> bool:
    return moment is not None and (now - moment).total_seconds() <= seconds
