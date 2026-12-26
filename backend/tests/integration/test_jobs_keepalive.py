"""The lease renewal and the beat survive what happens during a long job (R-A3, m5-02)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import JobContext, JobStatus, hold_lease
from app.platform.jobs.keepalive import keep_lease
from app.platform.jobs.retry import utc_now
from tests.integration.idempotency_support import take_over
from tests.integration.jobs_support import FakeClock, Harness
from tests.integration.test_database_outage import DatabaseForwarder, free_local_port

pytestmark = pytest.mark.anyio
LEASE_SECONDS = 0.9  # renewed every 0.3 s


class RealClock(FakeClock):
    def __call__(self) -> datetime:
        return utc_now()


@pytest.fixture
async def direct(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Harness]:
    """A second worker's view of the same database."""
    database = Database(database_settings)
    try:
        yield Harness(database, RealClock())
    finally:
        await database.dispose()


async def locked_until(harness: Harness) -> datetime:
    async with harness.sessions() as session:
        value = await session.scalar(text("SELECT locked_until FROM jobs"))
    assert isinstance(value, datetime)
    return value


async def eventually(condition: Callable[[], object], seconds: float = 10) -> None:
    async with asyncio.timeout(seconds):
        met = condition()
        while not met:
            await asyncio.sleep(0.02)
            met = condition()


async def renewed(harness: Harness) -> None:
    before = await locked_until(harness)
    async with asyncio.timeout(10):
        current = before
        while current <= before:
            await asyncio.sleep(0.02)
            current = await locked_until(harness)


async def test_one_failed_renewal_does_not_end_the_renewal(
    direct: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    extend = direct.repository.extend_lease

    async def flaky(*args: object, **kwargs: object) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("short database fault")
        return await extend(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(direct.repository, "extend_lease", flaky)

    async def handler(_: JobContext) -> None:
        await eventually(lambda: calls >= 2)
        await renewed(direct)

    direct.handle("demo", handler)
    job_id = await direct.enqueue()
    assert await direct.worker(lease_seconds=LEASE_SECONDS).run_once() is True
    detail = await direct.detail(job_id)
    assert (detail.job.status, detail.job.attempts) == (JobStatus.SUCCEEDED, 1)


async def test_the_renewal_outlives_a_transaction_longer_than_the_statement_limit(
    direct: Harness, database_settings: Settings
) -> None:
    """The job holds its own row lock for several statement limits and longer than the lease."""
    settings = database_settings.model_copy(update={"database_statement_timeout_ms": 300})
    database = Database(settings)
    beats: list[int] = []
    during: list[int] = []
    try:
        busy = Harness(database, RealClock())

        async def handler(context: JobContext) -> None:
            async with busy.sessions() as session, session.begin():
                await hold_lease(session, context)
                before = len(beats)
                await asyncio.sleep(1.5)  # the duration is the point of this test
                during.append(len(beats) - before)
                assert await locked_until(direct) < utc_now()  # nobody could renew it
                assert await direct.repository.claim("w2", timedelta(seconds=30)) is None
            await renewed(direct)
            assert await locked_until(direct) > utc_now()
            assert await direct.repository.claim("w2", timedelta(seconds=30)) is None

        busy.handle("demo", handler)
        job_id = await busy.enqueue()
        worker = busy.worker(lease_seconds=LEASE_SECONDS, on_beat=lambda: beats.append(1))
        assert await worker.run_once() is True
        detail = await direct.detail(job_id)
    finally:
        await database.dispose()
    assert during[0] >= 3, "a job waiting on its own lock is busy, not hung"
    assert (detail.job.status, detail.job.last_error) == (JobStatus.SUCCEEDED, None)
    assert [a.outcome for a in detail.attempts] == ["succeeded"]


@pytest.mark.loopback
async def test_a_database_restart_during_a_job(
    direct: Harness, database_settings: Settings
) -> None:
    """Every connection is cut and new ones are refused for a while; the job keeps its lease."""
    forwarder = DatabaseForwarder(
        database_settings.postgres_host, database_settings.postgres_port, free_local_port()
    )
    await forwarder.start()
    database = Database(
        database_settings.model_copy(
            update={"postgres_host": "127.0.0.1", "postgres_port": forwarder.port}
        )
    )
    beats: list[int] = []
    try:
        cut_off = Harness(database, RealClock())

        async def handler(_: JobContext) -> None:
            await renewed(direct)
            await forwarder.stop()
            before = len(beats)
            await asyncio.sleep(0.7)  # at least one renewal fails
            assert len(beats) > before  # the beat does not need the database
            await forwarder.start()
            await renewed(direct)

        cut_off.handle("demo", handler)
        job_id = await cut_off.enqueue()
        worker = cut_off.worker(lease_seconds=LEASE_SECONDS, on_beat=lambda: beats.append(1))
        assert await worker.run_once() is True
        detail = await direct.detail(job_id)
    finally:
        await database.dispose()
        await forwarder.stop()
    assert [a.outcome for a in detail.attempts] == ["succeeded"]


async def test_a_lost_lease_is_never_renewed(
    clean_tables: Engine, database_settings: Settings
) -> None:
    """After a takeover the old execution still runs, but it must leave the new lease alone."""
    database = Database(database_settings)
    harness = Harness(database, FakeClock())
    leases: list[datetime] = []

    async def handler(_: JobContext) -> None:
        await take_over(harness, "new")
        leases.append(await locked_until(harness))
        harness.clock.advance(seconds=5)  # a renewal now would be visible
        await asyncio.sleep(1.0)  # three renewal intervals of the old execution
        leases.append(await locked_until(harness))

    try:
        harness.handle("demo", handler)
        job_id = await harness.enqueue()
        await harness.worker("old", lease_seconds=LEASE_SECONDS).run_once()
        detail = await harness.detail(job_id)
    finally:
        await database.dispose()
    assert leases[0] == leases[1]
    assert (detail.job.status, detail.job.attempts) == (JobStatus.RUNNING, 2)


async def test_a_renewal_without_an_answer_is_given_up_in_time_for_the_next() -> None:
    """A silent database never reports an error, so the call itself has a limit."""
    lease = 3.0
    calls: list[float] = []
    started = asyncio.get_running_loop().time()

    async def extend() -> bool:
        calls.append(asyncio.get_running_loop().time() - started)
        if len(calls) == 1:
            await asyncio.Event().wait()
        return False  # ends the renewal

    async with asyncio.timeout(lease):
        await keep_lease(extend, lease, {})
    assert len(calls) == 2
    assert calls[1] < 0.8 * lease
