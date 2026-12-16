"""Crash, lease-expiry and takeover simulation for the job idempotency tests (SHOP-052)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from app.platform.jobs import JobContext, JobHandler, JobResult
from app.platform.jobs.repository import ClaimedJob
from tests.integration.jobs_support import Harness

LEASE = timedelta(seconds=30)


class ProcessCrash(BaseException):  # not an Exception: the worker must not catch it
    """The worker process dies: nothing after this point runs, the job stays `running`."""


def crash_after(handler: JobHandler) -> JobHandler:
    """The handler commits its own work, then the process dies before the job is marked."""

    async def crashing(context: JobContext) -> JobResult | None:
        await handler(context)
        raise ProcessCrash

    return crashing


async def expire_and_reclaim(harness: Harness) -> None:
    """The lease passes, another worker's claim requeues the job, and its back-off ends."""
    harness.clock.advance(seconds=31)
    assert await harness.repository.claim("sweeper", LEASE) is None  # reclaimed, backing off
    harness.clock.advance(seconds=300)


async def take_over(harness: Harness, worker_id: str) -> ClaimedJob:
    """Another worker reclaims the expired job and claims its next attempt."""
    await expire_and_reclaim(harness)
    claimed = await harness.repository.claim(worker_id, LEASE)
    assert claimed is not None
    return claimed


def context_of(job: ClaimedJob, worker_id: str) -> JobContext:
    return JobContext(
        job.id,
        job.job_type,
        job.payload,
        job.attempt,
        job.correlation_id,
        job.actor_id,
        job.max_attempts,
        worker_id,
    )


def as_worker(context: JobContext, worker_id: str, attempt: int | None = None) -> JobContext:
    return replace(context, worker_id=worker_id, attempt=attempt or context.attempt)
