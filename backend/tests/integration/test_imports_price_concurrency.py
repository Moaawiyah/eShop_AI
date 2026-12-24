"""Price writers that overlap: import, price sync, approval and the history order (FR-IMP-010,
FR-IMP-012 for price sync, AC-025); and a row the database refuses while the import runs."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogImportWriter, CatalogPriceSync, import_writer
from app.modules.catalog.import_models import ImportAction
from app.modules.catalog.price_changes import record_price_change
from tests.integration.admin_support import signed_in
from tests.integration.imports_parity_support import change, history_count
from tests.integration.imports_support import fetch, make_catalog, scalar
from tests.integration.price_sync_support import approvals, price_of, run_sync
from tests.integration.test_catalog_import_writer import apply, upsert

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
CODE = "4006381333931"


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    await make_catalog(database)
    await apply(database, upsert(1, status="active", price_cents=10_000))
    try:
        yield database
    finally:
        await database.dispose()


def product_id(engine: Engine) -> int:
    return int(scalar(engine, "SELECT id FROM products WHERE external_id = 'e1'"))


@pytest.mark.parametrize("proposed", [11_000, 20_000], ids=["would apply", "would hold"])
async def test_a_sync_that_overlaps_an_import_does_not_apply_its_stale_read(
    database: Database, clean_tables: Engine, proposed: int
) -> None:
    async with database.session() as session:
        writer = CatalogImportWriter(session, "feed")
        await writer.apply([upsert(1, price_cents=12_000)], NOW)  # holds the row lock
        sku = scalar(clean_tables, "SELECT sku FROM products")
        sync = asyncio.create_task(run_sync(database, {sku: proposed}))  # reads 10_000
        await asyncio.wait({sync}, timeout=1)
        assert not sync.done()  # waiting for the import's lock
        await session.commit()
    result = await sync
    assert result.summary["unchanged"] == 1
    assert price_of(clean_tables, product_id(clean_tables)) == 12_000
    assert history_count(clean_tables) == 1
    assert approvals(clean_tables) == []


async def test_an_import_writes_history_from_the_price_left_by_a_sync_it_waited_for(
    database: Database, clean_tables: Engine
) -> None:
    async with database.session() as session:
        await CatalogPriceSync(session).apply_price(
            product_id(clean_tables), 8_000, source="simulator", simulated=True, now=NOW
        )

        async def late_import() -> None:
            async with database.session() as other:
                await CatalogImportWriter(other, "feed").apply([upsert(1, price_cents=13_000)], NOW)
                await other.commit()

        running = asyncio.create_task(late_import())
        await asyncio.wait({running}, timeout=1)
        assert not running.done()
        await session.commit()
    await running
    rows = fetch(
        clean_tables,
        "SELECT old_price_cents, new_price_cents FROM price_history ORDER BY id",
    )
    assert rows == [(10_000, 8_000), (8_000, 13_000)]


async def test_a_stale_sync_read_leaves_the_pending_approval(
    database: Database, clean_tables: Engine
) -> None:
    sku = scalar(clean_tables, "SELECT sku FROM products")
    await run_sync(database, {sku: 20_000})
    async with database.session() as session:
        await CatalogImportWriter(session, "feed").apply([upsert(1, price_cents=12_000)], NOW)
        sync = asyncio.create_task(run_sync(database, {sku: 30_000}, NOW + timedelta(hours=1)))
        await asyncio.wait({sync}, timeout=1)
        assert not sync.done()
        await session.commit()
    assert (await sync).summary["unchanged"] == 1
    assert [row[2:] for row in approvals(clean_tables)] == [(10_000, 20_000, "pending")]


async def test_an_approval_waits_for_the_product_before_it_locks_the_approval(
    database: Database, database_settings: Settings, clean_tables: Engine
) -> None:
    """A sync holds the product and then supersedes the approval: no deadlock."""
    sku = scalar(clean_tables, "SELECT sku FROM products")
    await run_sync(database, {sku: 20_000})
    approval = scalar(clean_tables, "SELECT id FROM price_change_approvals")
    url = f"/api/v1/admin/price-sync/approvals/{approval}/approve"
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        async with database.session() as session:
            await CatalogPriceSync(session).lock(product_id(clean_tables))
            approving = asyncio.create_task(client.post(url))
            await asyncio.wait({approving}, timeout=1)
            assert not approving.done()
            await session.execute(text("SET LOCAL lock_timeout = '3s'"))
            await session.execute(text("UPDATE price_change_approvals SET status = 'superseded'"))
            await session.commit()
        response = await approving
    assert (response.status_code, response.json()["code"]) == (409, "price_approval_not_pending")
    assert price_of(clean_tables, product_id(clean_tables)) == 10_000


@pytest.mark.parametrize("writer", ["sync", "back office"])
async def test_history_is_in_the_order_of_the_changes_not_of_the_writers_clocks(
    database: Database, clean_tables: Engine, writer: str
) -> None:
    """The second change comes from a writer whose transaction and clock started first."""
    ident = product_id(clean_tables)

    async def write(session: AsyncSession, old: int, new: int, source: str, at: datetime) -> None:
        if writer == "sync":
            await CatalogPriceSync(session).apply_price(
                ident, new, source=source, simulated=True, now=at
            )
        else:
            record_price_change(session, ident, old, new, source=source)
            await session.flush()

    async with database.session() as early:
        await early.execute(text("SELECT 1"))  # its transaction starts first
        async with database.session() as late:
            await write(late, 10_000, 11_000, "first", NOW + timedelta(seconds=1))
            await late.commit()
        await write(early, 11_000, 12_000, "second", NOW)
        await early.commit()
    rows = fetch(clean_tables, "SELECT source FROM price_history ORDER BY changed_at, id")
    assert rows == [("first",), ("second",)]


async def test_approving_a_held_change_of_an_archived_product_is_refused(
    database: Database, database_settings: Settings, clean_tables: Engine
) -> None:
    sku = scalar(clean_tables, "SELECT sku FROM products")
    await run_sync(database, {sku: 20_000})
    change(clean_tables, "UPDATE products SET status = 'archived'")
    approval = scalar(clean_tables, "SELECT id FROM price_change_approvals")
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        response = await client.post(f"/api/v1/admin/price-sync/approvals/{approval}/approve")
    assert (response.status_code, response.json()["code"]) == (409, "price_product_archived")
    assert price_of(clean_tables, product_id(clean_tables)) == 10_000
    assert history_count(clean_tables) == 0
    assert len(approvals(clean_tables, "pending")) == 1  # still there to be rejected


async def test_a_row_the_database_refuses_fails_alone(
    database: Database, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another writer takes a GTIN after the import read the keys; a later row of the batch
    matches the product whose update was rolled back."""
    await apply(database, upsert(2, gtin=CODE))
    real = import_writer.load_lookups

    async def blind(*args: Any, **kwargs: Any) -> Any:
        lookups = await real(*args, **kwargs)
        lookups.gtin_owner.clear()
        return lookups

    monkeypatch.setattr(import_writer, "load_lookups", blind)
    outcomes = await apply(
        database,
        upsert(1, gtin=CODE, price_cents=11_000, status="active"),
        upsert(3, mpn=None, sku="FEED-E1"),
        upsert(1, name="Still works", price_cents=10_000, status="active"),
        upsert(4),
    )
    assert [o.action for o in outcomes] == [
        ImportAction.FAILED,
        ImportAction.FAILED,
        ImportAction.UPDATED,
        ImportAction.CREATED,
    ]
    assert history_count(clean_tables) == 0
