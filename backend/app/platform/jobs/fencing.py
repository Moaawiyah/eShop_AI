"""Lease fencing for handler transactions (ADR-0016).

A worker whose lease expired may still be running while another worker has reclaimed the job.
`hold_lease` is called at the start of a handler transaction that writes side effects: it
takes a shared row lock on the job row if, and only if, this execution (worker and attempt) still
owns it, and holds that lock until the transaction ends. While it is held the reclaim step
(`FOR UPDATE SKIP LOCKED`) skips the job, and completion or lease extension wait, so the side
effects commit atomically with a verified lease and a stale execution can never commit them.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.jobs.errors import LeaseLostError
from app.platform.jobs.models import JobRow
from app.platform.jobs.registry import JobContext
from app.platform.jobs.states import JobStatus


async def hold_lease(session: AsyncSession, context: JobContext) -> None:
    """Raise `LeaseLostError` unless `context` still owns its job; else lock it until commit.

    A context without a `worker_id` (a handler called directly, not by the worker) is not fenced.
    """
    if not context.worker_id:
        return
    owned = await session.scalar(
        select(JobRow.id)
        .where(
            JobRow.id == context.job_id,
            JobRow.status == JobStatus.RUNNING,
            JobRow.locked_by == context.worker_id,
            JobRow.attempts == context.attempt,
        )
        .with_for_update(read=True)
    )
    if owned is None:
        raise LeaseLostError("The job lease is no longer held by this execution.")
