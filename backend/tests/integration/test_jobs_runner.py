"""Job runner against PostgreSQL (SHOP-052, ADR-0016): claiming, retries, DLQ, leases."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import (
    JobContext,
    JobResult,
    JobStatus,
    PermanentJobError,
    TransientJobError,
)
from tests.integration.jobs_support import POLICY, FakeClock, Harness

pytestmark = pytest.mark.anyio


@pytest.fixture
async def harness(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Harness]:
    database = Database(database_settings)
    try:
        yield Harness(database, FakeClock())
    finally:
        await database.dispose()


async def test_successful_job_is_recorded_with_one_attempt(harness: Harness) -> None:
    seen: list[JobContext] = []

    async def handler(context: JobContext) -> JobResult:
        seen.append(context)
        return JobResult(summary={"rows": 3})

    harness.handle("demo", handler)
    job_id = await harness.enqueue(payload={"batch": 1})
    assert await harness.worker().run_once() is True
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.SUCCEEDED
    assert detail.job.result == {"rows": 3}
    assert [a.outcome for a in detail.attempts] == ["succeeded"]
    assert seen[0].payload == {"batch": 1}
    assert seen[0].correlation_id == detail.job.correlation_id
    assert await harness.worker().run_once() is False  # nothing left


async def test_partial_result_sets_partially_succeeded(harness: Harness) -> None:
    async def handler(_: JobContext) -> JobResult:
        return JobResult(partial=True, summary={"failed_rows": 2})

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    await harness.worker().run_once()
    assert (await harness.detail(job_id)).job.status == JobStatus.PARTIALLY_SUCCEEDED


async def test_future_jobs_wait_for_their_run_time(harness: Harness) -> None:
    async def handler(_: JobContext) -> None:
        return None

    harness.handle("demo", handler)
    await harness.enqueue(run_at=harness.clock.now + timedelta(minutes=5))
    assert await harness.worker().run_once() is False
    harness.clock.advance(minutes=6)
    assert await harness.worker().run_once() is True


async def test_enqueue_with_the_same_key_returns_the_existing_job(
    harness: Harness, session: AsyncSession
) -> None:
    first = await harness.queue.enqueue(session, "demo", {"a": 1}, "key-1")
    again = await harness.queue.enqueue(session, "demo", {"a": 2}, "key-1")
    await session.commit()
    assert first.created
    assert not again.created
    assert again.job.id == first.job.id
    assert again.job.payload == {"a": 1}
    count = await session.scalar(text("SELECT count(*) FROM jobs"))
    assert count == 1


async def test_concurrent_enqueue_with_one_key_creates_one_job(harness: Harness) -> None:
    ids = await asyncio.gather(*[harness.enqueue(idempotency_key="race") for _ in range(8)])
    assert len(set(ids)) == 1


async def test_enqueue_rejects_secret_looking_or_oversized_payloads(
    harness: Harness, session: AsyncSession
) -> None:
    with pytest.raises(ValueError, match="sensitive"):
        await harness.queue.enqueue(session, "demo", {"nested": {"api_key": "x"}})
    with pytest.raises(ValueError, match="too large"):
        await harness.queue.enqueue(session, "demo", {"blob": "x" * 70_000})


async def test_two_workers_never_claim_the_same_job(harness: Harness) -> None:
    handled: list[int] = []

    async def handler(context: JobContext) -> None:
        handled.append(context.job_id)
        await asyncio.sleep(0.02)

    harness.handle("demo", handler)
    ids = [await harness.enqueue(payload={"n": n}) for n in range(12)]
    workers = [harness.worker(f"w{n}") for n in range(4)]

    async def drain(worker_index: int) -> None:
        while await workers[worker_index].run_once():
            pass

    await asyncio.gather(*(drain(n) for n in range(4)))
    assert sorted(handled) == sorted(ids)  # each exactly once
    for job_id in ids:
        assert (await harness.detail(job_id)).job.attempts == 1


async def test_transient_errors_retry_with_backoff_then_dead_letter(harness: Harness) -> None:
    async def handler(_: JobContext) -> None:
        raise TransientJobError("upstream timeout for jane@example.com")

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    worker = harness.worker()
    await worker.run_once()  # attempt 1
    job = (await harness.detail(job_id)).job
    assert job.status == JobStatus.QUEUED
    assert job.run_at == harness.clock.now + timedelta(seconds=10)  # full jitter ceiling
    assert await worker.run_once() is False  # still backing off
    harness.clock.advance(seconds=10)
    await worker.run_once()  # attempt 2: ceiling 20 s
    assert (await harness.detail(job_id)).job.run_at == harness.clock.now + timedelta(seconds=20)
    harness.clock.advance(seconds=20)
    await worker.run_once()  # attempt 3 = max
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.FAILED
    assert detail.job.dead_lettered_at == harness.clock.now
    assert detail.job.attempts == POLICY.max_attempts
    assert [a.outcome for a in detail.attempts] == ["transient_error"] * 3
    assert [a.attempt_number for a in detail.attempts] == [1, 2, 3]
    assert "jane@example.com" not in (detail.job.last_error or "")
    assert all(a.finished_at is not None and a.error for a in detail.attempts)


async def test_permanent_error_goes_straight_to_the_dead_letter_queue(harness: Harness) -> None:
    async def handler(_: JobContext) -> None:
        raise PermanentJobError("payload is invalid")

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    await harness.worker().run_once()
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.FAILED
    assert detail.job.dead_lettered_at is not None
    assert detail.job.attempts == 1
    assert [a.outcome for a in detail.attempts] == ["permanent_error"]


async def test_unexpected_errors_are_retried_like_transient_ones(harness: Harness) -> None:
    async def handler(_: JobContext) -> None:
        raise RuntimeError("boom")

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    await harness.worker().run_once()
    assert (await harness.detail(job_id)).job.status == JobStatus.QUEUED


async def test_job_without_a_handler_is_dead_lettered(harness: Harness) -> None:
    job_id = await harness.enqueue("unknown")
    await harness.worker().run_once()
    job = (await harness.detail(job_id)).job
    assert job.status == JobStatus.FAILED
    assert job.dead_lettered_at is not None


async def test_total_duration_limit_dead_letters_before_the_attempt_limit(
    harness: Harness,
) -> None:
    async def handler(_: JobContext) -> None:
        harness.clock.advance(hours=2)  # exceeds max_total_seconds (1 h)
        raise TransientJobError("slow")

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    await harness.worker().run_once()
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.FAILED
    assert detail.job.attempts == 1


async def test_expired_lease_is_reclaimed_and_counts_as_an_attempt(harness: Harness) -> None:
    async def handler(_: JobContext) -> None:
        return None

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    crashed = await harness.repository.claim("crashed", timedelta(seconds=30))
    assert crashed is not None
    assert await harness.repository.claim("other", timedelta(seconds=30)) is None  # leased
    harness.clock.advance(seconds=31)
    assert await harness.worker("rescuer").run_once() is False  # reclaimed, backing off
    harness.clock.advance(seconds=10)  # past the backoff after the lost attempt
    assert await harness.worker("rescuer").run_once() is True
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.SUCCEEDED
    assert [a.outcome for a in detail.attempts] == ["lease_expired", "succeeded"]
    assert detail.attempts[0].worker_id == "crashed"


async def test_lease_expiry_on_the_last_attempt_dead_letters(harness: Harness) -> None:
    job_id = await harness.enqueue()
    for number in range(POLICY.max_attempts):
        harness.clock.advance(seconds=200)  # past any backoff
        assert await harness.repository.claim(f"w{number}", timedelta(seconds=30)) is not None
        harness.clock.advance(seconds=31)
        await harness.repository.claim("sweeper", timedelta(seconds=30))  # reclaims
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.FAILED
    assert detail.job.dead_lettered_at is not None
    assert [a.outcome for a in detail.attempts] == ["lease_expired"] * POLICY.max_attempts


async def test_a_worker_that_lost_its_lease_cannot_overwrite_the_outcome(
    harness: Harness,
) -> None:
    job_id = await harness.enqueue()
    await harness.repository.claim("old", timedelta(seconds=30))
    harness.clock.advance(seconds=300)
    assert await harness.repository.claim("new", timedelta(seconds=30)) is None  # reclaimed
    harness.clock.advance(seconds=300)
    taken = await harness.repository.claim("new", timedelta(seconds=30))
    assert taken is not None
    assert not await harness.repository.succeed(job_id, "old", partial=False, summary={})
    assert await harness.repository.fail(job_id, "old", "late", permanent=True) is None
    assert (await harness.detail(job_id)).job.status == JobStatus.RUNNING


async def test_lease_is_extended_while_a_long_handler_runs(harness: Harness) -> None:
    started, finish = asyncio.Event(), asyncio.Event()

    async def handler(_: JobContext) -> None:
        started.set()
        await finish.wait()  # the handler runs until the test says so, however long that takes

    async def locked_until() -> object:
        async with harness.sessions() as session:
            return await session.scalar(text("SELECT locked_until FROM jobs"))

    harness.handle("demo", handler)
    await harness.enqueue()
    worker = harness.worker(lease_seconds=0.3)
    run = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(started.wait(), timeout=10)
    first = await locked_until()
    harness.clock.advance(seconds=0.2)
    # The heartbeat is the worker's own real timer (lease / 3); poll for its effect instead of
    # sleeping for a guessed duration. It sets `locked_until` from the (controlled) clock.
    second = first
    async with asyncio.timeout(10):
        while second == first:
            await asyncio.sleep(0.02)
            second = await locked_until()
    finish.set()
    await run
    assert first is not None
    assert second is not None
    assert second > first  # type: ignore[operator]


async def test_shutdown_cancellation_releases_the_job_without_counting_it(
    harness: Harness,
) -> None:
    started = asyncio.Event()

    async def handler(_: JobContext) -> None:
        started.set()
        await asyncio.sleep(30)

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    task = asyncio.create_task(harness.worker().run_once())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.QUEUED
    assert detail.job.attempts == 0
    assert detail.attempts == []


async def test_run_loop_finishes_the_current_job_then_stops(harness: Harness) -> None:
    started = asyncio.Event()
    stop = asyncio.Event()
    finished: list[int] = []

    async def handler(context: JobContext) -> None:
        started.set()
        await asyncio.sleep(0.2)
        finished.append(context.job_id)

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    await harness.enqueue(payload={"second": True})
    loop = asyncio.create_task(harness.worker().run(stop))
    await started.wait()
    stop.set()  # SIGTERM equivalent: no further claims, current job completes
    await asyncio.wait_for(loop, timeout=5)
    assert finished == [job_id]
    assert (await harness.detail(job_id)).job.status == JobStatus.SUCCEEDED
    assert (await harness.detail(job_id + 1)).job.status == JobStatus.QUEUED


async def test_run_loop_survives_a_failing_iteration(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = asyncio.Event()
    calls = 0
    worker = harness.worker()
    original = worker.run_once

    async def flaky() -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("database restarting")
        stop.set()
        return await original()

    monkeypatch.setattr(worker, "run_once", flaky)
    await asyncio.wait_for(worker.run(stop), timeout=5)
    assert calls == 2


async def test_a_long_job_keeps_the_worker_heartbeat_fresh(harness: Harness) -> None:
    """The heartbeat is written during a job too, so a long job stays healthy."""
    beats: list[float] = []

    async def handler(_: JobContext) -> None:
        await asyncio.sleep(0.8)

    harness.handle("demo", handler)
    await harness.enqueue()
    loop = asyncio.get_running_loop()
    worker = harness.worker(lease_seconds=0.3, on_beat=lambda: beats.append(loop.time()))
    await worker.run_once()
    assert len(beats) >= 3, "the keep-alive must beat while the handler is still running"
    gaps = [later - earlier for earlier, later in itertools.pairwise(beats)]
    assert max(gaps) < 0.3


async def test_a_job_that_never_ends_stops_the_heartbeat(harness: Harness) -> None:
    """A handler waiting forever does not block the event loop; only the time limit shows it."""
    beats: list[float] = []
    loop = asyncio.get_running_loop()

    async def handler(_: JobContext) -> None:
        await asyncio.sleep(1.2)

    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    started = loop.time()
    worker = harness.worker(
        lease_seconds=0.3, on_beat=lambda: beats.append(loop.time()), max_job_seconds=0.4
    )
    await worker.run_once()
    assert beats
    assert max(beats) - started < 0.9
    assert (await harness.detail(job_id)).job.status == JobStatus.SUCCEEDED  # it is not cut off


async def test_shutdown_does_not_wait_for_a_silent_database(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release is given up after its limit; the job comes back when the lease expires."""
    started = asyncio.Event()

    async def handler(_: JobContext) -> None:
        started.set()
        await asyncio.sleep(60)

    async def silent(*_: object) -> bool:
        await asyncio.sleep(60)
        return True

    monkeypatch.setattr("app.platform.jobs.runner.RELEASE_SECONDS", 0.2)
    monkeypatch.setattr(harness.repository, "release", silent)
    harness.handle("demo", handler)
    job_id = await harness.enqueue()
    task = asyncio.create_task(harness.worker().run_once())
    await started.wait()
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=5)
    assert done
    assert task.cancelled()
    assert (await harness.detail(job_id)).job.status == JobStatus.RUNNING
