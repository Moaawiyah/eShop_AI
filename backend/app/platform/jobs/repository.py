"""Worker-side persistence: claim, lease, completion and failure handling (ADR-0016).

Each method runs in its own short transaction on a fresh session. Rows are locked with
`FOR UPDATE SKIP LOCKED`, so concurrent workers never claim the same job. Completion
methods act only while the caller still owns the lease (`locked_by`, plus the attempt number
when given), so a worker whose lease expired cannot overwrite the outcome of the execution
that took over.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.telemetry import metrics
from app.core.telemetry.catalog import JOBS_FINISHED
from app.platform.jobs.models import JobAttemptRow, JobRow
from app.platform.jobs.retry import Clock, RetryPolicy, Uniform, redact_error
from app.platform.jobs.states import AttemptOutcome, JobStatus, ensure_transition

LEASE_EXPIRED_ERROR = "Worker lease expired before the job finished"


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: int
    job_type: str
    payload: dict[str, Any]
    attempt: int
    max_attempts: int
    correlation_id: str
    actor_id: int | None
    created_at: datetime
    trace_context: str | None = None


class JobRepository:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        policy: RetryPolicy,
        clock: Clock,
        uniform: Uniform,
    ) -> None:
        self._sessions = sessions
        self._policy = policy
        self._clock = clock
        self._uniform = uniform

    async def claim(self, worker_id: str, lease: timedelta) -> ClaimedJob | None:
        """Reclaim expired leases, then claim the oldest due queued job (None when idle)."""
        lost: list[tuple[str, JobStatus]] = []
        claimed = await self._claim(worker_id, lease, lost)
        for job_type, status in lost:  # committed: their worker could not report them
            outcome = "failed" if status is JobStatus.FAILED else "retried"
            metrics.count(JOBS_FINISHED, job_type=job_type, outcome=outcome)
        return claimed

    async def _claim(
        self, worker_id: str, lease: timedelta, lost: list[tuple[str, JobStatus]]
    ) -> ClaimedJob | None:
        now = self._clock()
        async with self._sessions() as session, session.begin():
            lost += await self._reclaim_expired(session, now)
            row = await session.scalar(
                select(JobRow)
                .where(JobRow.status == JobStatus.QUEUED, JobRow.run_at <= now)
                .order_by(JobRow.run_at, JobRow.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                return None
            ensure_transition(JobStatus.QUEUED, JobStatus.RUNNING)
            row.status = JobStatus.RUNNING
            row.attempts += 1
            row.locked_by = worker_id
            row.locked_until = now + lease
            row.started_at = row.started_at or now
            session.add(
                JobAttemptRow(
                    job_id=row.id,
                    attempt_number=row.attempts,
                    worker_id=worker_id,
                    started_at=now,
                    outcome=AttemptOutcome.RUNNING,
                )
            )
            return ClaimedJob(
                row.id,
                row.job_type,
                row.payload,
                row.attempts,
                row.max_attempts,
                row.correlation_id or "",
                row.actor_id,
                row.created_at,
                row.trace_context,
            )

    async def extend_lease(
        self, job_id: int, worker_id: str, lease: timedelta, attempt: int | None = None
    ) -> bool:
        """Push the lease out; False when this execution no longer owns the job."""
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(JobRow)
                .where(
                    JobRow.id == job_id,
                    JobRow.status == JobStatus.RUNNING,
                    JobRow.locked_by == worker_id,
                    *([JobRow.attempts == attempt] if attempt is not None else []),
                )
                .values(locked_until=self._clock() + lease)
            )
            return bool(getattr(result, "rowcount", 0))

    async def release(self, job_id: int, worker_id: str, attempt: int | None = None) -> bool:
        """Give an unfinished job back on shutdown; the interrupted attempt is not counted."""
        async with self._sessions() as session, session.begin():
            row = await self._owned(session, job_id, worker_id, attempt)
            if row is None:
                return False
            ensure_transition(JobStatus.RUNNING, JobStatus.QUEUED)
            await session.execute(
                delete(JobAttemptRow).where(
                    JobAttemptRow.job_id == job_id, JobAttemptRow.attempt_number == row.attempts
                )
            )
            row.status, row.run_at = JobStatus.QUEUED, self._clock()
            row.attempts -= 1
            self._release(row)
            return True

    async def succeed(
        self,
        job_id: int,
        worker_id: str,
        *,
        partial: bool,
        summary: dict[str, Any],
        attempt: int | None = None,
    ) -> bool:
        status = JobStatus.PARTIALLY_SUCCEEDED if partial else JobStatus.SUCCEEDED
        outcome = AttemptOutcome(status.value)
        async with self._sessions() as session, session.begin():
            row = await self._owned(session, job_id, worker_id, attempt)
            if row is None:
                return False
            ensure_transition(JobStatus.RUNNING, status)
            now = self._clock()
            row.status, row.result, row.finished_at = status, summary or None, now
            row.last_error = None
            self._release(row)
            await self._close_attempt(session, row, outcome, None, now)
            return True

    async def fail(
        self,
        job_id: int,
        worker_id: str,
        error: str,
        *,
        permanent: bool,
        attempt: int | None = None,
    ) -> JobStatus | None:
        """Record a failed attempt: retry with backoff, or dead-letter. None if lease lost."""
        message = redact_error(error)
        async with self._sessions() as session, session.begin():
            row = await self._owned(session, job_id, worker_id, attempt)
            if row is None:
                return None
            outcome = (
                AttemptOutcome.PERMANENT_ERROR if permanent else AttemptOutcome.TRANSIENT_ERROR
            )
            return await self._apply_failure(session, row, outcome, message)

    async def _apply_failure(
        self, session: AsyncSession, row: JobRow, outcome: AttemptOutcome, message: str
    ) -> JobStatus:
        now = self._clock()
        row.last_error = message
        self._release(row)
        await self._close_attempt(session, row, outcome, message, now)
        permanent = outcome is AttemptOutcome.PERMANENT_ERROR
        if permanent or self._policy.exhausted(row.attempts, row.created_at, now):
            ensure_transition(JobStatus.RUNNING, JobStatus.FAILED)
            row.status, row.finished_at, row.dead_lettered_at = JobStatus.FAILED, now, now
            return JobStatus.FAILED
        ensure_transition(JobStatus.RUNNING, JobStatus.QUEUED)
        row.status = JobStatus.QUEUED
        row.run_at = now + self._policy.delay(row.attempts, self._uniform)
        return JobStatus.QUEUED

    async def _reclaim_expired(
        self, session: AsyncSession, now: datetime
    ) -> list[tuple[str, JobStatus]]:
        """A lost execution counts as an attempt: requeue it or dead-letter it."""
        rows = await session.scalars(
            select(JobRow)
            .where(JobRow.status == JobStatus.RUNNING, JobRow.locked_until < now)
            .with_for_update(skip_locked=True)
        )
        return [
            (
                row.job_type,
                await self._apply_failure(
                    session, row, AttemptOutcome.LEASE_EXPIRED, LEASE_EXPIRED_ERROR
                ),
            )
            for row in rows
        ]

    @staticmethod
    async def _owned(
        session: AsyncSession, job_id: int, worker_id: str, attempt: int | None = None
    ) -> JobRow | None:
        """The locked row when this execution (worker, and attempt when given) owns it."""
        row = await session.get(JobRow, job_id, with_for_update=True, populate_existing=True)
        if row is None or row.status != JobStatus.RUNNING or row.locked_by != worker_id:
            return None
        if attempt is not None and row.attempts != attempt:
            return None
        return row

    @staticmethod
    def _release(row: JobRow) -> None:
        row.locked_by = None
        row.locked_until = None

    @staticmethod
    async def _close_attempt(
        session: AsyncSession,
        row: JobRow,
        outcome: AttemptOutcome,
        error: str | None,
        now: datetime,
    ) -> None:
        await session.execute(
            update(JobAttemptRow)
            .where(
                JobAttemptRow.job_id == row.id,
                JobAttemptRow.attempt_number == row.attempts,
                JobAttemptRow.outcome == AttemptOutcome.RUNNING,
            )
            .values(outcome=outcome, finished_at=now, error=error)
        )
