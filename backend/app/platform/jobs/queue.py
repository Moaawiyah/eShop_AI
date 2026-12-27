"""Public job API: enqueue, read, retry, discard, cancel (ADR-0016).

Every method takes the caller's `AsyncSession` and never commits, so a job can be enqueued
in the same transaction as the business write that causes it (like `app.platform.audit`).
Retry, discard and cancel are audited. The admin UI (SHOP-056) is built on this class.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_request_id
from app.core.redaction import is_sensitive
from app.core.telemetry import tracing
from app.platform import audit
from app.platform.jobs.errors import InvalidJobStateError, JobNotFoundError
from app.platform.jobs.models import JobAttemptRow, JobRow
from app.platform.jobs.retry import Clock, RetryPolicy, utc_now
from app.platform.jobs.states import JobStatus, ensure_transition
from app.platform.jobs.views import (
    EnqueueResult,
    JobDetail,
    JobFilters,
    JobPage,
    JobView,
    attempt_view,
    job_view,
)

MAX_PAYLOAD_BYTES = 64 * 1024
MAX_PAGE_SIZE = 200


def _check_payload(payload: dict[str, Any]) -> None:
    """Payloads reference records by ID: refuse secret-looking keys and oversized bodies."""

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if is_sensitive(str(key)):
                    raise ValueError(f"job payload key {key!r} looks sensitive")
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(payload)
    if len(json.dumps(payload, default=str)) > MAX_PAYLOAD_BYTES:
        raise ValueError("job payload is too large")


class JobQueue:
    def __init__(self, policy: RetryPolicy | None = None, clock: Clock = utc_now) -> None:
        self._policy = policy or RetryPolicy()
        self._clock = clock

    async def enqueue(
        self,
        session: AsyncSession,
        job_type: str,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        *,
        run_at: datetime | None = None,
        actor_id: int | None = None,
        retry_of: int | None = None,
    ) -> EnqueueResult:
        """Insert a queued job; a repeated `idempotency_key` returns the existing job."""
        body = payload or {}
        _check_payload(body)
        now = self._clock()
        statement = (
            insert(JobRow)
            .values(
                job_type=job_type,
                payload=body,
                status=JobStatus.QUEUED,
                attempts=0,
                max_attempts=self._policy.max_attempts,
                run_at=run_at or now,
                actor_id=actor_id,
                correlation_id=get_request_id() or uuid.uuid4().hex,
                trace_context=tracing.context(),
                idempotency_key=idempotency_key,
                retry_of=retry_of,
                created_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[JobRow.idempotency_key],
                index_where=JobRow.idempotency_key.is_not(None),
            )
            .returning(JobRow.id)
        )
        job_id = (await session.execute(statement)).scalar_one_or_none()
        if job_id is not None:
            return EnqueueResult(job_view(await self._row(session, job_id)), created=True)
        existing = await session.scalar(
            select(JobRow).where(JobRow.idempotency_key == idempotency_key)
        )
        assert existing is not None  # the conflicting row is committed or in our transaction  # noqa: S101
        return EnqueueResult(job_view(existing), created=False)

    async def get(self, session: AsyncSession, job_id: int) -> JobDetail | None:
        row = await session.get(JobRow, job_id)
        if row is None:
            return None
        attempts = await session.scalars(
            select(JobAttemptRow)
            .where(JobAttemptRow.job_id == job_id)
            .order_by(JobAttemptRow.attempt_number)
        )
        return JobDetail(job_view(row), [attempt_view(a) for a in attempts])

    async def list_jobs(
        self,
        session: AsyncSession,
        filters: JobFilters | None = None,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> JobPage:
        """Newest first. `dead_lettered=True` is the DLQ view (discarded jobs are hidden)."""
        f = filters or JobFilters()
        conditions = []
        if f.status:
            conditions.append(JobRow.status == f.status)
        if f.job_type:
            conditions.append(JobRow.job_type == f.job_type)
        if f.dead_lettered is True:
            conditions += [JobRow.dead_lettered_at.is_not(None), JobRow.discarded_at.is_(None)]
        elif f.dead_lettered is False:
            conditions.append(
                or_(JobRow.dead_lettered_at.is_(None), JobRow.discarded_at.is_not(None))
            )
        if f.created_from:
            conditions.append(JobRow.created_at >= f.created_from)
        if f.created_to:
            conditions.append(JobRow.created_at < f.created_to)
        total = await session.scalar(select(func.count()).select_from(JobRow).where(*conditions))
        rows = await session.scalars(
            select(JobRow)
            .where(*conditions)
            .order_by(JobRow.id.desc())
            .limit(max(1, min(limit, MAX_PAGE_SIZE)))
            .offset(max(0, offset))
        )
        return JobPage([job_view(r) for r in rows], total or 0)

    async def list_dead_lettered(
        self, session: AsyncSession, *, limit: int = 50, offset: int = 0
    ) -> JobPage:
        return await self.list_jobs(
            session, JobFilters(dead_lettered=True), limit=limit, offset=offset
        )

    async def retries_of(self, session: AsyncSession, job_id: int) -> list[int]:
        """IDs of the jobs created by retrying `job_id`, oldest first (FR-IMP-016)."""
        rows = await session.scalars(
            select(JobRow.id).where(JobRow.retry_of == job_id).order_by(JobRow.id)
        )
        return list(rows)

    async def retry(self, session: AsyncSession, job_id: int, actor_id: int) -> EnqueueResult:
        """Create a new job linked to a failed or partially succeeded one (FR-IMP-016).

        The idempotency key `retry-of:<id>` makes a repeated retry return the first one.
        """
        row = await self._row(session, job_id)
        if row.status not in (JobStatus.FAILED, JobStatus.PARTIALLY_SUCCEEDED) or row.discarded_at:
            raise InvalidJobStateError("only failed or partially succeeded jobs can be retried")
        result = await self.enqueue(
            session,
            row.job_type,
            row.payload,
            f"retry-of:{job_id}",
            actor_id=actor_id,
            retry_of=job_id,
        )
        if result.created:
            changes = {"retry_job_id": {"before": None, "after": result.job.id}}
            await self._audit(session, actor_id, "job.retry", job_id, changes)
        return result

    async def discard(self, session: AsyncSession, job_id: int, actor_id: int) -> JobView:
        """Remove a dead-lettered job from the DLQ view (the record is kept)."""
        row = await self._row(session, job_id, lock=True)
        if row.dead_lettered_at is None or row.discarded_at is not None:
            raise InvalidJobStateError("only a dead-lettered job can be discarded")
        row.discarded_at = self._clock()
        changes = {"discarded_at": {"before": None, "after": row.discarded_at}}
        await self._audit(session, actor_id, "job.discard", job_id, changes)
        return job_view(row)

    async def cancel(self, session: AsyncSession, job_id: int, actor_id: int) -> JobView:
        """Cancel a job that has not started."""
        row = await self._row(session, job_id, lock=True)
        before = JobStatus(row.status)
        ensure_transition(before, JobStatus.CANCELLED)
        row.status = JobStatus.CANCELLED
        row.finished_at = self._clock()
        changes: audit.ChangeSet = {
            "status": {"before": before, "after": JobStatus.CANCELLED},
            "finished_at": {"before": None, "after": row.finished_at},
        }
        await self._audit(session, actor_id, "job.cancel", job_id, changes)
        return job_view(row)

    @staticmethod
    async def _row(session: AsyncSession, job_id: int, *, lock: bool = False) -> JobRow:
        row = await session.get(JobRow, job_id, with_for_update=lock, populate_existing=lock)
        if row is None:
            raise JobNotFoundError(f"job {job_id} not found")
        return row

    @staticmethod
    async def _audit(
        session: AsyncSession, actor_id: int, action: str, job_id: int, changes: audit.ChangeSet
    ) -> None:
        await audit.record(session, audit.AuditActor.user(actor_id), action, "job", job_id, changes)
