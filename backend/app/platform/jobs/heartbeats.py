"""The worker's sign of life for other processes (ADR-0027): one row per worker in PostgreSQL.

The heartbeat files only work inside the worker's container; the Watchdog (ADR-0028) runs in
another one with a read-only database role. The row carries the time of the last beat of the job
loop, not the time of the write: a worker whose loop hangs goes stale here too.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.platform.jobs.models import WorkerHeartbeatRow
from app.platform.jobs.retry import Clock, utc_now

logger = logging.getLogger(__name__)

REPORT_SECONDS = 15.0
CALL_LIMIT_SECONDS = 10.0
FAREWELL_LIMIT_SECONDS = 2.0  # part of the shutdown, which has a limit of its own
RETENTION = timedelta(days=7)


class WorkerState(StrEnum):
    IDLE = "idle"
    BUSY = "busy"
    STOPPED = "stopped"  # a clean shutdown; a killed worker keeps its last state and goes stale


@dataclass(frozen=True, slots=True)
class Pulse:
    state: WorkerState
    state_since: datetime
    last_beat_at: datetime


class WorkerPulse:
    """In-memory state of this worker; `on_beat` also touches the heartbeat file.

    A beat needs a good iteration or a running job; `on_turn` also runs after a failed one.
    """

    def __init__(
        self,
        on_beat: Callable[[], None] | None = None,
        clock: Clock = utc_now,
        on_turn: Callable[[], None] | None = None,
    ) -> None:
        self.turn = on_turn or (lambda: None)
        self._on_beat = on_beat or (lambda: None)
        self._clock = clock
        self.started_at = clock()
        self.current = Pulse(WorkerState.IDLE, self.started_at, self.started_at)

    def beat(self) -> None:
        self.current = Pulse(self.current.state, self.current.state_since, self._clock())
        self._on_beat()
        self.turn()

    def enter(self, state: WorkerState) -> None:
        if state is not self.current.state:
            now = self._clock()
            self.current = Pulse(state, now, now)


class HeartbeatReporter:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        worker_id: str,
        pulse: WorkerPulse,
        *,
        interval_seconds: float = REPORT_SECONDS,
    ) -> None:
        self._sessions = sessions
        self._worker_id = worker_id
        self._pulse = pulse
        self._interval = interval_seconds
        self._written: Pulse | None = None
        self._storing = False

    async def run(self) -> None:
        """Report until cancelled; an outage is retried and never touches the job loop."""
        pruned = False
        while True:
            try:
                async with asyncio.timeout(CALL_LIMIT_SECONDS):
                    await self.write()
                    if not pruned:  # rows appear only when a worker starts, so this is enough
                        await self.prune()
                        pruned = True
                self._storing = True
            except Exception as error:  # also a schema older than this release
                self._storing = False
                logger.warning("Worker heartbeat not stored", extra={"error": type(error).__name__})
            await asyncio.sleep(self._interval)

    async def farewell(self) -> None:
        """Best effort at a clean shutdown; no attempt while the database is already failing."""
        if not self._storing:
            return
        self._pulse.enter(WorkerState.STOPPED)
        try:
            async with asyncio.timeout(FAREWELL_LIMIT_SECONDS):
                await self.write()
        except Exception as error:
            logger.warning("Worker stop not stored", extra={"error": type(error).__name__})

    async def write(self) -> None:
        """Store the current pulse; nothing to do when there was no beat since the last one."""
        pulse = self._pulse.current
        if pulse == self._written:
            return
        changing = {
            "state": pulse.state,
            "state_since": pulse.state_since,
            "last_beat_at": pulse.last_beat_at,
        }
        statement = insert(WorkerHeartbeatRow).values(
            worker_id=self._worker_id, started_at=self._pulse.started_at, **changing
        )
        async with self._sessions() as session, session.begin():
            await session.execute(
                statement.on_conflict_do_update(index_elements=["worker_id"], set_=changing)
            )
        self._written = pulse

    async def prune(self) -> None:
        """Forget workers that have been gone for a week."""
        cutoff = self._pulse.current.last_beat_at - RETENTION
        async with self._sessions() as session, session.begin():
            await session.execute(
                delete(WorkerHeartbeatRow).where(WorkerHeartbeatRow.last_beat_at < cutoff)
            )
