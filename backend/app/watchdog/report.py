"""What the internal port serves: metrics, a small status document and the liveness answer.

Everything comes from memory, so an answer never waits for a dependency. The HTTP server runs in
its own thread; each round replaces the snapshot as a whole.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus

from app.core.telemetry import catalog
from app.core.telemetry.catalog import Metric
from app.platform.telemetry import Reading
from app.watchdog.checks import Round, overdue, waited
from app.watchdog.probes import JobReading
from app.watchdog.states import State, Tracker

Values = dict[tuple[Metric, tuple[tuple[str, str], ...]], float]
MISSED_ROUNDS = 3  # after this many the numbers are old: they disappear and liveness fails


@dataclass(frozen=True, slots=True)
class Snapshot:
    at: float  # Unix time
    clock: float  # monotonic
    states: Mapping[str, tuple[State, float]]
    values: Reading


class Report:
    def __init__(
        self,
        interval_seconds: float,
        limit_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._keep = interval_seconds * MISSED_ROUNDS + limit_seconds
        self._clock = clock
        self._started = clock()
        self._last: Snapshot | None = None

    def complete(self, found: Round, trackers: Mapping[str, Tracker]) -> None:
        states = {name: (tracker.state, tracker.since) for name, tracker in trackers.items()}
        self._last = Snapshot(time.time(), self._clock(), states, _values(found, states))

    def _age(self) -> float:
        return self._clock() - (self._last.clock if self._last else self._started)

    def alive(self) -> bool:
        """Rounds are completed, whatever they find. A restart cannot repair a dependency."""
        return self._age() <= self._keep

    def reading(self) -> Reading:
        """For the scrape; the heartbeat stays when the rest is too old."""
        last = self._last
        if last is None:
            return {}
        heartbeat: Values = {(catalog.WATCHDOG_LAST_ROUND, ()): last.at}
        age = self._clock() - last.clock
        if age > self._keep:
            return heartbeat
        grown = {k: v + age if k[0].grows else v for k, v in last.values.items()}
        return grown | heartbeat

    def liveness(self) -> tuple[HTTPStatus, bytes]:
        alive = self.alive()
        status = HTTPStatus.OK if alive else HTTPStatus.SERVICE_UNAVAILABLE
        return status, json.dumps({"status": "ok" if alive else "unavailable"}).encode()

    def status(self) -> tuple[HTTPStatus, bytes]:
        """States and times only: no numbers, reasons, addresses or versions."""
        last = self._last if self.alive() else None
        states = last.states if last else {}
        overall = max((state for state, _ in states.values()), default=State.UNKNOWN)
        document = {
            "status": overall.label,
            "last_round_at": _iso(last.at) if last else None,
            "components": {
                name: {"state": state.label, "since": _iso(since)}
                for name, (state, since) in sorted(states.items())
            },
        }
        return HTTPStatus.OK, json.dumps(document).encode()


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, UTC).isoformat(timespec="seconds")


def _values(found: Round, states: Mapping[str, tuple[State, float]]) -> Values:
    values: Values = {
        (catalog.WATCHDOG_STATE, (("component", name), ("state", state.label))): float(
            state is current
        )
        for name, (current, _) in states.items()
        for state in State
    }
    for name, answer in (("database", found.database), ("redis", found.redis), ("api", found.api)):
        if answer.error is None:
            values[(catalog.WATCHDOG_ANSWER, (("dependency", name),))] = answer.seconds
    budgets = found.budgets.value
    values[(catalog.SAMPLE_OK, (("source", "budgets"),))] = float(budgets is not None)
    for item in budgets or []:
        labels = (("provider", item.provider), ("budget", item.budget))
        values[(catalog.BUDGET_USED, labels)] = item.used
        values[(catalog.BUDGET_LIMIT, labels)] = item.limit
    jobs = found.jobs.value
    values[(catalog.SAMPLE_OK, (("source", "database"),))] = float(jobs is not None)
    return values if jobs is None else values | _job_values(jobs)


def _job_values(reading: JobReading) -> Values:
    stats, signals = reading.stats, reading.signals
    values: Values = {
        (catalog.DB_SERVER_CONNECTIONS, ()): reading.connections,
        (catalog.DB_SERVER_LIMIT, ()): reading.connections_limit,
        (catalog.JOBS_QUEUE_DEPTH, (("state", "due"),)): stats.due,
        (catalog.JOBS_QUEUE_DEPTH, (("state", "scheduled"),)): stats.scheduled,
        (catalog.JOBS_QUEUE_DEPTH, (("state", "running"),)): stats.running,
        (catalog.JOBS_OLDEST_DUE_AGE, ()): waited(reading),
        (catalog.JOBS_RETRYING, ()): signals.retrying,
        (catalog.JOBS_DEAD_LETTERS, ()): stats.dead_letters,
        (catalog.JOBS_NEW_DEAD_LETTERS, ()): signals.new_dead_letters,
        (catalog.WORKERS_ALIVE, ()): signals.fresh_workers,
        (catalog.WORKERS_SILENT, ()): signals.stale_workers,
    }
    for name, late in overdue(reading).items():
        values[(catalog.SCHEDULE_OVERDUE, (("schedule", name),))] = late
    if signals.last_beat_at is not None:
        age = (reading.at - signals.last_beat_at).total_seconds()
        values[(catalog.WORKER_BEAT_AGE, ())] = max(0.0, age)
    return values
