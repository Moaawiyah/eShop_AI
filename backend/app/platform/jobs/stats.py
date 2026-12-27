"""The state of the job system for metrics: one statement on indexed columns (SHOP-088).

The Watchdog (SHOP-090) needs the same numbers and can use the same function with its own,
read-only connection.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.jobs.heartbeats import WorkerState
from app.platform.jobs.models import JobRow, JobScheduleSlotRow, WorkerHeartbeatRow
from app.platform.jobs.schedule import ScheduleSpec, slot_starts
from app.platform.jobs.states import JobStatus

SCHEDULE_GRACE = timedelta(seconds=120)  # the scheduler ticks every 15 seconds
ALIVE_WITHIN = timedelta(seconds=60)  # a worker stores its beat every 15 seconds


@dataclass(frozen=True, slots=True)
class JobStats:
    due: int
    scheduled: int
    running: int
    dead_letters: int
    last_beat_at: datetime | None  # of any worker, also one that stopped cleanly
    overdue: dict[str, bool]  # enabled schedules only
    workers_alive: int  # not stopped, with a beat within `ALIVE_WITHIN`


def due_slot(spec: ScheduleSpec, now: datetime) -> datetime:
    """The newest slot that must have fired by now."""
    return slot_starts(spec, now - SCHEDULE_GRACE, timedelta(0))[-1]


async def job_stats(
    session: AsyncSession, schedules: Collection[ScheduleSpec], now: datetime
) -> JobStats:
    waiting = select(func.count()).where(JobRow.status == JobStatus.QUEUED)
    beat = WorkerHeartbeatRow
    due, scheduled, running, dead_letters, last_beat_at, workers_alive = (
        await session.execute(
            select(
                waiting.where(JobRow.run_at <= now).scalar_subquery(),
                waiting.where(JobRow.run_at > now).scalar_subquery(),
                select(func.count()).where(JobRow.status == JobStatus.RUNNING).scalar_subquery(),
                select(func.count())
                .where(JobRow.dead_lettered_at.is_not(None), JobRow.discarded_at.is_(None))
                .scalar_subquery(),
                select(func.max(beat.last_beat_at)).scalar_subquery(),
                select(func.count())
                .where(beat.last_beat_at > now - ALIVE_WITHIN, beat.state != WorkerState.STOPPED)
                .scalar_subquery(),
            )
        )
    ).one()
    enabled = {spec.name: spec for spec in schedules if spec.enabled}
    slot = JobScheduleSlotRow
    rows = await session.execute(
        select(slot.schedule_name, func.max(slot.slot_start).label("newest"))
        .where(slot.schedule_name.in_(sorted(enabled)))
        .group_by(slot.schedule_name)
    )
    newest = {row.schedule_name: row.newest for row in rows}
    return JobStats(
        due,
        scheduled,
        running,
        dead_letters,
        last_beat_at,
        overdue={
            name: name not in newest or newest[name] < due_slot(spec, now)
            for name, spec in enabled.items()
        },
        workers_alive=workers_alive,
    )
