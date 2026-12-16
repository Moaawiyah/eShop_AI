"""Single-run schedules (ADR-0016): the unique slot row decides which instance fires.

Every worker ticks. For each enabled schedule the tick inserts `job_schedule_slots
(schedule_name, slot_start)` with `ON CONFLICT DO NOTHING` and, only when it inserted the
row, enqueues the job in the same transaction. Slots are aligned to the Unix epoch, so every
instance computes the same `slot_start`. The current slot always fires; older slots fire
only within `missed_window` (never an unbounded replay after downtime).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.platform.jobs.models import JobScheduleSlotRow
from app.platform.jobs.queue import JobQueue
from app.platform.jobs.retry import Clock, utc_now

logger = logging.getLogger(__name__)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ScheduleSpec:
    name: str
    job_type: str
    interval_seconds: int
    enabled: bool = False  # external-source schedules must stay disabled by default
    payload: dict[str, Any] = field(default_factory=dict)


def slot_starts(spec: ScheduleSpec, now: datetime, missed_window: timedelta) -> list[datetime]:
    """Aligned slot starts to fire at `now`, oldest first (always includes the current one)."""
    interval = timedelta(seconds=spec.interval_seconds)
    current = EPOCH + ((now - EPOCH) // interval) * interval
    slots = [current]
    previous = current - interval
    while previous >= now - missed_window:
        slots.append(previous)
        previous -= interval
    return sorted(slots)


class Scheduler:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        queue: JobQueue,
        specs: list[ScheduleSpec],
        *,
        missed_window_seconds: float = 900.0,
        clock: Clock = utc_now,
    ) -> None:
        self._sessions = sessions
        self._queue = queue
        self._specs = specs
        self._window = timedelta(seconds=missed_window_seconds)
        self._clock = clock

    async def tick(self) -> int:
        """Fire every due slot of every enabled schedule; returns how many this call fired."""
        fired = 0
        now = self._clock()
        for spec in self._specs:
            if not spec.enabled:
                continue
            for slot in slot_starts(spec, now, self._window):
                fired += await self._fire(spec, slot, now)
        return fired

    async def _fire(self, spec: ScheduleSpec, slot: datetime, now: datetime) -> int:
        async with self._sessions() as session, session.begin():
            slot_id = (
                await session.execute(
                    insert(JobScheduleSlotRow)
                    .values(schedule_name=spec.name, slot_start=slot, created_at=now)
                    .on_conflict_do_nothing(index_elements=["schedule_name", "slot_start"])
                    .returning(JobScheduleSlotRow.id)
                )
            ).scalar_one_or_none()
            if slot_id is None:
                return 0  # another instance fired this slot
            enqueued = await self._queue.enqueue(
                session,
                spec.job_type,
                spec.payload,
                f"schedule:{spec.name}:{slot.isoformat()}",
            )
            await session.execute(
                update(JobScheduleSlotRow)
                .where(JobScheduleSlotRow.id == slot_id)
                .values(job_id=enqueued.job.id)
            )
        logger.info("Schedule fired", extra={"schedule": spec.name, "slot_start": slot.isoformat()})
        return 1
