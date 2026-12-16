"""The price sync job: threshold, supersede, idempotent slots and the schedule (SHOP-059)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.handlers import build_schedules
from app.modules.imports.price_sync import JOB_PRICE_SYNC, price_sync_handler
from app.platform.jobs import JobContext, JobQueue, PermanentJobError, Scheduler
from tests.integration.imports_support import scalar
from tests.integration.jobs_support import POLICY, FakeClock, Harness
from tests.integration.price_sync_support import (
    SLOT,
    approvals,
    history,
    make_products,
    price_of,
    run_sync,
    runner,
)

pytestmark = pytest.mark.anyio
NEXT_SLOT = SLOT + timedelta(hours=1)


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


async def test_small_changes_apply_at_once_with_one_history_row_each(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 20_000})
    result = await run_sync(database, {"A": 13_000, "B": 20_500})  # +30% exactly, +2.5%
    assert result.summary["applied"] == 2
    assert result.summary["held"] == 0
    assert price_of(clean_tables, ids["A"]) == 13_000
    assert history(clean_tables, ids["A"]) == [(10_000, 13_000, "simulator", True)]
    assert history(clean_tables, ids["B"]) == [(20_000, 20_500, "simulator", True)]
    assert approvals(clean_tables) == []


async def test_a_change_above_the_threshold_is_held_and_never_applied(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    result = await run_sync(database, {"A": 13_001})
    assert (result.summary["applied"], result.summary["held"]) == (0, 1)
    assert price_of(clean_tables, ids["A"]) == 10_000
    assert history(clean_tables, ids["A"]) == []
    assert approvals(clean_tables) == [(1, ids["A"], 10_000, 13_001, "pending")]
    run = scalar(clean_tables, "SELECT simulated AND source = 'simulator' FROM price_sync_runs")
    assert run is True


async def test_unchanged_prices_and_unknown_skus_do_nothing(
    database: Database, clean_tables: Engine
) -> None:
    await make_products(database, {"A": 10_000, "B": 500})
    result = await run_sync(database, {"A": 10_000})  # B has no record
    assert (result.summary["examined"], result.summary["unchanged"]) == (2, 2)
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 0


async def test_a_rerun_of_the_same_slot_changes_nothing_twice(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 20_000})
    targets = {"A": 10_500, "B": 40_000}
    first, second = await run_sync(database, targets), await run_sync(database, targets)
    assert first.summary["applied"] == 1
    assert second.summary == {"already_ran": True}
    assert len(history(clean_tables, ids["A"])) == 1
    assert len(approvals(clean_tables)) == 1
    assert scalar(clean_tables, "SELECT count(*) FROM price_sync_runs") == 1


async def test_concurrent_runs_of_one_slot_apply_once(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    await asyncio.gather(*(run_sync(database, {"A": 10_900}) for _ in range(4)))
    assert len(history(clean_tables, ids["A"])) == 1
    assert scalar(clean_tables, "SELECT count(*) FROM price_sync_runs") == 1


async def test_a_newer_proposal_supersedes_the_pending_one(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    await run_sync(database, {"A": 20_000})
    await run_sync(database, {"A": 5_000}, NEXT_SLOT)
    assert [(a[3], a[4]) for a in approvals(clean_tables)] == [
        (20_000, "superseded"),
        (5_000, "pending"),
    ]
    assert price_of(clean_tables, ids["A"]) == 10_000


async def test_an_applied_change_supersedes_a_pending_approval(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    await run_sync(database, {"A": 20_000})
    await run_sync(database, {"A": 10_300}, NEXT_SLOT)
    assert [a[4] for a in approvals(clean_tables)] == ["superseded"]
    assert price_of(clean_tables, ids["A"]) == 10_300


async def test_a_price_edited_by_hand_during_the_run_is_left_alone(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    from app.modules.catalog import CatalogPriceSync

    real = CatalogPriceSync.prices

    async def stale(self: CatalogPriceSync, sources: object = ()):  # type: ignore[no-untyped-def]
        found = await real(self, sources)  # type: ignore[arg-type]
        await self._session.execute(text("UPDATE products SET price_cents = 9000"))
        return found

    CatalogPriceSync.prices = stale  # type: ignore[method-assign]
    try:
        result = await run_sync(database, {"A": 10_500})
    finally:
        CatalogPriceSync.prices = real  # type: ignore[method-assign]
    assert result.summary["unchanged"] == 1
    assert price_of(clean_tables, ids["A"]) == 9_000
    assert history(clean_tables, ids["A"]) == []


async def test_only_the_configured_sources_are_repriced(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 10_000})
    with clean_tables.begin() as conn:
        conn.execute(text("UPDATE products SET source = 'other' WHERE sku = 'B'"))
    await run_sync(database, {"A": 10_100, "B": 10_100}, sources=["other"])
    assert price_of(clean_tables, ids["A"]) == 10_000
    assert price_of(clean_tables, ids["B"]) == 10_100


async def test_archived_products_are_not_repriced(database: Database, clean_tables: Engine) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 10_000})
    with clean_tables.begin() as conn:
        conn.execute(text("UPDATE products SET status = 'archived' WHERE sku = 'B'"))
    result = await run_sync(database, {"A": 10_100, "B": 10_100})
    assert result.summary["examined"] == 1
    assert price_of(clean_tables, ids["B"]) == 10_000


async def _statuses_of(clean_tables: Engine, **by_sku: str) -> None:
    with clean_tables.begin() as conn:
        for sku, status in by_sku.items():
            conn.execute(
                text("UPDATE products SET status = :s WHERE sku = :k"), {"s": status, "k": sku}
            )


async def test_by_default_only_active_products_are_repriced(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "D": 10_000, "R": 10_000})
    await _statuses_of(clean_tables, D="draft", R="archived")
    result = await run_sync(database, {"A": 10_100, "D": 10_100, "R": 10_100})
    assert result.summary["examined"] == 1
    assert price_of(clean_tables, ids["A"]) == 10_100
    assert price_of(clean_tables, ids["D"]) == 10_000
    assert price_of(clean_tables, ids["R"]) == 10_000
    assert history(clean_tables, ids["D"]) == []
    assert history(clean_tables, ids["R"]) == []


async def test_draft_products_are_repriced_only_when_configured(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000, "D": 10_000, "R": 10_000})
    await _statuses_of(clean_tables, D="draft", R="archived")
    result = await run_sync(
        database, {"A": 10_100, "D": 10_100, "R": 10_100}, statuses=["draft", "active"]
    )
    assert result.summary["examined"] == 2
    assert price_of(clean_tables, ids["D"]) == 10_100
    assert price_of(clean_tables, ids["R"]) == 10_000


async def test_a_manual_run_follows_the_same_status_scope(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"D": 10_000})
    await _statuses_of(clean_tables, D="draft")
    async with database.session() as session:
        queued = await JobQueue().enqueue(
            session, JOB_PRICE_SYNC, {"slot": SLOT.isoformat(), "trigger": "manual"}
        )
        await session.commit()
    handler = price_sync_handler(runner(database, {"D": 10_100}), database.sessions)
    payload = {"slot": SLOT.isoformat(), "trigger": "manual"}
    result = await handler(JobContext(queued.job.id, JOB_PRICE_SYNC, payload, 1, "cid"))
    assert result is not None
    assert result.summary["examined"] == 0
    assert price_of(clean_tables, ids["D"]) == 10_000


async def test_the_handler_rejects_a_job_without_a_slot(database: Database) -> None:
    handler = price_sync_handler(runner(database, {}), database.sessions)
    with pytest.raises(PermanentJobError):
        await handler(JobContext(999, JOB_PRICE_SYNC, {}, 1, "cid"))
    with pytest.raises(PermanentJobError):
        await handler(JobContext(1, JOB_PRICE_SYNC, {"slot": "garbage"}, 1, "cid"))


async def test_the_schedule_is_off_by_default_and_fires_once_per_slot(
    database: Database, clean_tables: Engine
) -> None:
    default = {s.name: s for s in build_schedules(Settings(_env_file=None))}
    assert default["price-sync"].enabled is False
    on = {
        s.name: s
        for s in build_schedules(Settings(_env_file=None, schedule_price_sync_enabled=True))
    }
    spec = on["price-sync"]
    assert spec.enabled
    assert spec.job_type == JOB_PRICE_SYNC
    clock = FakeClock(datetime(2026, 12, 16, 12, 20, tzinfo=UTC))
    from app.platform.jobs import JobQueue

    schedulers = [Scheduler(database.sessions, JobQueue(POLICY, clock), [spec], clock=clock)]
    schedulers *= 4
    assert sum(await asyncio.gather(*(s.tick() for s in schedulers))) == 1
    assert scalar(clean_tables, "SELECT count(*) FROM jobs WHERE job_type = 'price_sync'") == 1


async def test_a_scheduled_job_takes_its_slot_from_the_idempotency_key(
    database: Database, clean_tables: Engine
) -> None:
    ids = await make_products(database, {"A": 10_000})
    harness = Harness(database, FakeClock(SLOT))
    handler = price_sync_handler(runner(database, {"A": 10_400}), database.sessions)
    harness.handle(JOB_PRICE_SYNC, handler)
    await harness.enqueue(JOB_PRICE_SYNC, idempotency_key=f"schedule:price-sync:{SLOT.isoformat()}")
    assert await harness.worker().run_once()
    assert price_of(clean_tables, ids["A"]) == 10_400
    assert scalar(clean_tables, "SELECT trigger FROM price_sync_runs") == "scheduled"


async def test_apply_price_edge_cases(database: Database, clean_tables: Engine) -> None:
    from app.modules.catalog import CatalogPriceSync, PriceChangedError
    from app.modules.catalog.price_sync import ProductGoneError

    ids = await make_products(database, {"A": 10_000})
    with clean_tables.begin() as conn:
        conn.execute(text("UPDATE products SET list_price_cents = 11000"))
    async with database.session() as session:
        sync = CatalogPriceSync(session)
        with pytest.raises(ProductGoneError):
            await sync.apply_price(9999, 1, source="s", simulated=True, now=SLOT)
        assert not await sync.apply_price(ids["A"], 10_000, source="s", simulated=True, now=SLOT)
        with pytest.raises(PriceChangedError):
            await sync.apply_price(
                ids["A"], 12_000, source="s", simulated=True, now=SLOT, expected_old=5_000
            )
        # already at the proposed price although the expectation is stale: nothing to do
        assert not await sync.apply_price(
            ids["A"], 10_000, source="s", simulated=True, now=SLOT, expected_old=5_000
        )
        assert await sync.apply_price(ids["A"], 12_000, source="s", simulated=False, now=SLOT)
        await session.commit()
    assert price_of(clean_tables, ids["A"]) == 12_000
    assert history(clean_tables, ids["A"]) == [(10_000, 12_000, "s", False)]
    # the list price (11,000) fell below the new price, so it is cleared
    assert scalar(clean_tables, "SELECT list_price_cents FROM products") is None
