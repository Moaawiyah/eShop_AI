"""`price_sync` under crashes, lease expiry, retries and concurrency (SHOP-052).

Guarantee: one run per slot and exactly one `price_history` row per applied change, however often
the job is executed; a crash before the commit rolls the whole run back.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.product_data.models import PriceRecord
from app.modules.imports.price_sync import JOB_PRICE_SYNC, PriceSyncRunner, price_sync_handler
from app.platform.jobs import JobRegistry, JobStatus, LeaseLostError
from tests.integration.idempotency_support import (
    LEASE,
    ProcessCrash,
    context_of,
    crash_after,
    expire_and_reclaim,
    take_over,
)
from tests.integration.imports_support import fetch
from tests.integration.jobs_support import FakeClock, Harness
from tests.integration.price_sync_support import SLOT, FixedSource, history, make_products, price_of

pytestmark = pytest.mark.anyio


class HookedSource(FixedSource):
    """Runs `before` inside the fetch: to block, to crash, or to count."""

    def __init__(self, prices: dict[str, int], before: object = None) -> None:
        super().__init__(prices)
        self._before = before

    async def fetch_prices(self) -> list[PriceRecord]:
        if self._before is not None:
            await self._before()  # type: ignore[operator]
        return await super().fetch_prices()


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


def handler_for(database: Database, source: FixedSource):  # type: ignore[no-untyped-def]
    runner = PriceSyncRunner(
        database.sessions,
        lambda slot, baseline: source,
        threshold_percent=30,
        sources=[],
        clock=lambda: SLOT,
    )
    return price_sync_handler(runner, database.sessions)


async def enqueued(harness: Harness) -> int:
    return await harness.enqueue(JOB_PRICE_SYNC, payload={"slot": SLOT.isoformat()})


def runs(engine: Engine) -> int:
    return len(fetch(engine, "SELECT id FROM price_sync_runs"))


async def test_a_crash_before_the_commit_rolls_the_run_back_and_the_retry_applies_it_once(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 10_000})

    async def die() -> None:
        raise ProcessCrash

    harness = Harness(database, FakeClock())
    harness.handle(JOB_PRICE_SYNC, handler_for(database, HookedSource({"A": 10_100}, die)))
    await enqueued(harness)
    with pytest.raises(ProcessCrash):  # (a) after the prices were read and before the commit
        await harness.worker("w1").run_once()
    assert runs(clean_tables) == 0
    assert price_of(clean_tables, ids["A"]) == 10_000
    assert history(clean_tables, ids["A"]) == []
    await expire_and_reclaim(harness)
    harness.registry = JobRegistry()
    harness.handle(JOB_PRICE_SYNC, handler_for(database, FixedSource({"A": 10_100})))
    assert await harness.worker("w2").run_once() is True
    assert runs(clean_tables) == 1
    assert len(history(clean_tables, ids["A"])) == 1


async def test_a_crash_after_the_commit_is_not_applied_again_when_reclaimed(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    handler = handler_for(database, FixedSource({"A": 10_100}))
    harness = Harness(database, FakeClock())
    job_id = await enqueued(harness)
    harness.handle(JOB_PRICE_SYNC, crash_after(handler))  # (b)
    with pytest.raises(ProcessCrash):
        await harness.worker("w1").run_once()
    assert len(history(clean_tables, ids["A"])) == 1
    await expire_and_reclaim(harness)
    harness.registry = JobRegistry()
    harness.handle(JOB_PRICE_SYNC, handler)
    assert await harness.worker("w2").run_once() is True
    detail = await harness.detail(job_id)
    assert detail.job.status == JobStatus.SUCCEEDED
    assert detail.job.result == {"already_ran": True}
    assert runs(clean_tables) == 1
    assert len(history(clean_tables, ids["A"])) == 1
    assert price_of(clean_tables, ids["A"]) == 10_100


async def test_a_retry_after_a_transient_error_applies_the_change_once(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    state = {"fail": True}

    async def flaky() -> None:
        if state.pop("fail", False):
            raise RuntimeError("source unavailable")

    harness = Harness(database, FakeClock())
    harness.handle(JOB_PRICE_SYNC, handler_for(database, HookedSource({"A": 10_100}, flaky)))
    await enqueued(harness)
    worker = harness.worker()
    await worker.run_once()  # (c) transient failure: rolled back
    assert runs(clean_tables) == 0
    harness.clock.advance(seconds=300)
    await worker.run_once()
    assert runs(clean_tables) == 1
    assert len(history(clean_tables, ids["A"])) == 1


async def wait_for_lock_waiter(engine: Engine) -> None:
    """Return once some database session is waiting for a lock (polls; no guessed delay)."""
    async with asyncio.timeout(10):
        while True:
            with engine.connect() as conn:
                waiting = conn.execute(text("SELECT count(*) FROM pg_locks WHERE NOT granted"))
                if waiting.scalar_one() > 0:
                    return
            await asyncio.sleep(0.02)


async def test_two_concurrent_executions_of_one_slot_change_nothing_twice(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        entered.set()
        await release.wait()

    slow = handler_for(database, HookedSource({"A": 10_100}, hold))
    quick = handler_for(database, FixedSource({"A": 10_100}))
    harness = Harness(database, FakeClock())
    job_id = await enqueued(harness)
    job = await harness.repository.claim("w1", LEASE)
    assert job is not None
    context = context_of(job, "")
    first = asyncio.create_task(slow(context))
    await entered.wait()
    second = asyncio.create_task(quick(context))  # waits on the slot row the first one holds
    await wait_for_lock_waiter(clean_tables)  # the second execution is blocked on the slot row
    assert not second.done()
    release.set()
    results = [await first, await second]
    assert [r.summary.get("already_ran") for r in results if r] == [None, True]
    assert runs(clean_tables) == 1
    assert len(history(clean_tables, ids["A"])) == 1
    assert job_id == job.id


async def test_a_stale_execution_cannot_commit_a_run(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    harness = Harness(database, FakeClock())
    await enqueued(harness)
    stale = await harness.repository.claim("old", LEASE)
    assert stale is not None
    await take_over(harness, "new")
    handler = handler_for(database, FixedSource({"A": 10_100}))
    with pytest.raises(LeaseLostError):
        await handler(context_of(stale, "old"))
    assert runs(clean_tables) == 0
    assert price_of(clean_tables, ids["A"]) == 10_000
