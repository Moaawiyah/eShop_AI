"""Lease fencing (SHOP-052, ADR-0016): a stale execution cannot commit side effects."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import JobContext, JobStatus, LeaseLostError, hold_lease
from tests.integration.idempotency_support import LEASE, context_of, take_over
from tests.integration.jobs_support import FakeClock, Harness

pytestmark = pytest.mark.anyio


@pytest.fixture
async def harness(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Harness]:
    database = Database(database_settings)
    try:
        yield Harness(database, FakeClock())
    finally:
        await database.dispose()


async def fenced(harness: Harness, context: JobContext) -> None:
    async with harness.sessions() as session, session.begin():
        await hold_lease(session, context)


async def test_only_the_owning_execution_passes_the_fence(harness: Harness) -> None:
    await harness.enqueue()
    job = await harness.repository.claim("w1", LEASE)
    assert job is not None
    owner = context_of(job, "w1")
    await fenced(harness, owner)
    await fenced(harness, context_of(job, ""))  # called directly, not by a worker: not fenced
    for other in (context_of(job, "w2"), JobContext(job.id, "demo", {}, 2, "c", worker_id="w1")):
        with pytest.raises(LeaseLostError):
            await fenced(harness, other)


async def test_a_finished_or_requeued_job_fails_the_fence(harness: Harness) -> None:
    await harness.enqueue()
    job = await harness.repository.claim("w1", LEASE)
    assert job is not None
    assert await harness.repository.succeed(job.id, "w1", partial=False, summary={})
    with pytest.raises(LeaseLostError):
        await fenced(harness, context_of(job, "w1"))


async def test_a_stale_execution_fails_the_fence_after_the_takeover(harness: Harness) -> None:
    await harness.enqueue()
    stale = await harness.repository.claim("old", LEASE)
    assert stale is not None
    fresh = await take_over(harness, "new")
    assert fresh.attempt == 2
    with pytest.raises(LeaseLostError):
        await fenced(harness, context_of(stale, "old"))
    await fenced(harness, context_of(fresh, "new"))


async def test_a_held_lease_blocks_the_reclaim_until_the_transaction_ends(
    harness: Harness,
) -> None:
    job_id = await harness.enqueue()
    job = await harness.repository.claim("w1", LEASE)
    assert job is not None
    async with harness.sessions() as session, session.begin():
        await hold_lease(session, context_of(job, "w1"))
        harness.clock.advance(seconds=31)  # the lease is over, but a side effect is committing
        assert await harness.repository.claim("sweeper", LEASE) is None
        assert (await harness.detail(job_id)).job.status == JobStatus.RUNNING  # not reclaimed
    assert await harness.repository.claim("sweeper", LEASE) is None  # now reclaimed
    detail = await harness.detail(job_id)
    assert [a.outcome for a in detail.attempts] == ["lease_expired"]


async def test_the_runner_records_nothing_for_an_execution_that_lost_its_lease(
    harness: Harness,
) -> None:
    async def handler(context: JobContext) -> None:
        await take_over(harness, "new")  # the lease expired and another worker took the job
        await fenced(harness, context)  # the stale execution's next transaction

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    assert await harness.worker("old").run_once() is True
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.RUNNING  # owned by the new execution
    assert detail.job.attempts == 2
    assert [a.outcome for a in detail.attempts] == ["lease_expired", "running"]


async def test_completion_and_lease_calls_also_check_the_attempt_number(
    harness: Harness,
) -> None:
    job_id = await harness.enqueue()
    job = await harness.repository.claim("w1", LEASE)
    assert job is not None
    wrong = job.attempt + 1
    assert not await harness.repository.extend_lease(job_id, "w1", LEASE, attempt=wrong)
    assert not await harness.repository.succeed(
        job_id, "w1", partial=False, summary={}, attempt=wrong
    )
    assert await harness.repository.fail(job_id, "w1", "x", permanent=True, attempt=wrong) is None
    assert not await harness.repository.release(job_id, "w1", attempt=wrong)
    assert (await harness.detail(job_id)).job.status == JobStatus.RUNNING
    assert await harness.repository.extend_lease(job_id, "w1", LEASE, attempt=job.attempt)
    assert await harness.repository.succeed(
        job_id, "w1", partial=False, summary={}, attempt=job.attempt
    )
