"""Signs of trouble in the job system for the Watchdog (SHOP-090), next to `job_stats`.

Only states and times are read, by a role that may read nothing else (migration 0028).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.platform.jobs.heartbeats import WorkerState
from app.platform.jobs.models import JobRow, JobScheduleSlotRow, WorkerHeartbeatRow
from app.platform.jobs.states import JobStatus
from app.platform.jobs.stats import CLOCK_TOLERANCE

NEW_LETTER_WINDOW = timedelta(hours=1)
LONGEST_LEASE = timedelta(hours=1)  # the maximum of JOB_LEASE_SECONDS
RECENT_JOBS = 100  # the newest rows by ID: there is no index on the start or end time


@dataclass(frozen=True, slots=True)
class JobSignals:
    new_dead_letters: int  # within an hour, also those that were retried or discarded since
    retrying: int
    oldest_due_at: datetime | None
    leased: int  # running jobs whose worker still renews the lease
    last_activity_at: datetime | None  # newest start or end among the newest jobs
    last_beat_at: datetime | None  # none: no worker ever started
    fresh_workers: int
    # Silent or with a beat from the future; not stopped cleanly and not replaced by a later one.
    stale_workers: int
    newest_start_at: datetime | None
    fired_schedules: frozenset[str]  # every schedule that ever ran


async def job_signals(session: AsyncSession, now: datetime, silent: timedelta) -> JobSignals:
    """`silent`: the age from which a beat is stale.

    Times in the future are ignored: one wrong row must not hide a dead worker for years."""
    latest = now + CLOCK_TOLERANCE
    queued = JobRow.status == JobStatus.QUEUED
    recent = (
        select(JobRow.started_at, JobRow.finished_at)
        .order_by(JobRow.id.desc())
        .limit(RECENT_JOBS)
        .subquery()
    )
    started = select(func.max(recent.c.started_at)).where(recent.c.started_at <= latest)
    finished = select(func.max(recent.c.finished_at)).where(recent.c.finished_at <= latest)
    worker, later = WorkerHeartbeatRow, aliased(WorkerHeartbeatRow)
    beat = worker.last_beat_at
    replaced = exists(
        select(later.started_at).where(later.started_at > beat, later.started_at <= latest)
    )
    letters, retrying, due, leased, activity, last_beat, fresh, stale, newest = (
        await session.execute(
            select(
                select(func.count())
                .where(JobRow.dead_lettered_at > now - NEW_LETTER_WINDOW)
                .scalar_subquery(),
                select(func.count()).where(queued, JobRow.attempts > 0).scalar_subquery(),
                select(func.min(JobRow.run_at))
                .where(queued, JobRow.run_at <= now)
                .scalar_subquery(),
                select(func.count())
                .where(
                    JobRow.status == JobStatus.RUNNING,
                    JobRow.locked_until.between(now, now + LONGEST_LEASE + CLOCK_TOLERANCE),
                )
                .scalar_subquery(),
                func.greatest(started.scalar_subquery(), finished.scalar_subquery()),
                select(func.max(beat)).where(beat <= latest).scalar_subquery(),
                select(func.count())
                .where(beat.between(now - silent, latest), worker.state != WorkerState.STOPPED)
                .scalar_subquery(),
                select(func.count())
                .where(
                    ~beat.between(now - silent, latest),
                    worker.state != WorkerState.STOPPED,
                    ~replaced,
                )
                .scalar_subquery(),
                select(func.max(worker.started_at))
                .where(worker.started_at <= latest)
                .scalar_subquery(),
            )
        )
    ).one()
    fired = await session.scalars(select(JobScheduleSlotRow.schedule_name).distinct())
    return JobSignals(
        letters, retrying, due, leased, activity, last_beat, fresh, stale, newest, frozenset(fired)
    )
