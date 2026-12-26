"""The public catalog import interface: plan, apply, price history (SHOP-055, FR-IMP-005/010)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_models import (
    DuplicateKind,
    ImportAction,
    ImportImage,
    ProductUpsert,
)
from tests.integration.imports_support import fetch, make_catalog, scalar

pytestmark = pytest.mark.anyio
T0 = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
IMAGE = ImportImage("/demo/placeholders/audio.svg", "CC0", "Synthetic", "A photo")


def upsert(n: int = 1, **over: object) -> ProductUpsert:
    values: dict[str, object] = {
        "row_number": n + 1,
        "source": "feed",
        "external_id": f"e{n}",
        "name": f"Laptop {n}",
        "description": "Plain text",
        "brand": "Acme",
        "category_slug": "laptops",
        "price_cents": 100_000,
        "sku": None,
        "gtin": None,
        "mpn": None,
        "status": "draft",
        "specifications": {"ram_gb": Decimal(16)},
        "image": None,
    }
    return ProductUpsert(**{**values, **over})  # type: ignore[arg-type]


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings):  # type: ignore[no-untyped-def]
    database = Database(database_settings)
    await make_catalog(database)
    yield database
    await database.dispose()


async def apply(database: Database, *rows: ProductUpsert, now: datetime = T0, plan: bool = False):  # type: ignore[no-untyped-def]
    async with database.session() as session:
        writer = CatalogImportWriter(session, "feed")
        outcomes = await (writer.plan(rows) if plan else writer.apply(rows, now))
        await session.commit()
    return outcomes


async def test_a_plan_reports_the_outcome_and_writes_nothing(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1))
    before = fetch(clean_tables, "SELECT count(*) FROM products, brands")
    outcomes = await apply(
        database, upsert(1, price_cents=5), upsert(2, brand="Newbrand"), plan=True
    )
    assert [(o.action, o.price_changed) for o in outcomes] == [
        (ImportAction.UPDATED, True),
        (ImportAction.CREATED, False),
    ]
    assert fetch(clean_tables, "SELECT count(*) FROM products, brands") == before
    assert fetch(clean_tables, "SELECT count(*) FROM price_history") == [(0,)]
    assert fetch(clean_tables, "SELECT count(*) FROM brands WHERE slug = 'newbrand'") == [(0,)]


async def test_creating_stores_provenance_stock_specs_and_an_image(
    database: Database, clean_tables: Engine
) -> None:
    (created,) = await apply(database, upsert(1, image=IMAGE, status="active"))
    assert created.action is ImportAction.CREATED
    assert created.product_id
    rows = fetch(
        clean_tables,
        "SELECT source, external_id, status, last_synced_at, sku FROM products",
    )
    assert rows == [("feed", "e1", "active", T0, "FEED-E1")]
    assert fetch(clean_tables, "SELECT on_hand FROM inventory_items") == [(0,)]
    assert fetch(clean_tables, "SELECT value_numeric FROM product_specs") == [(Decimal("16.000"),)]
    assert fetch(clean_tables, "SELECT storage_key, license, position FROM product_images") == [
        ("demo/placeholders/audio.svg", "CC0", 0)
    ]


async def test_an_unchanged_row_changes_nothing_but_the_sync_stamp(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1, gtin="4006381333931", image=IMAGE))
    before = fetch(clean_tables, "SELECT updated_at FROM products")
    (outcome,) = await apply(
        database, upsert(1, gtin="4006381333931", image=IMAGE), now=T0 + timedelta(days=1)
    )
    assert outcome.action is ImportAction.UNCHANGED
    assert fetch(clean_tables, "SELECT updated_at FROM products") == before
    assert fetch(clean_tables, "SELECT last_synced_at FROM products") == [(T0 + timedelta(days=1),)]
    assert fetch(clean_tables, "SELECT count(*) FROM price_history") == [(0,)]


async def test_missing_optional_values_never_clear_existing_ones(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1, gtin="4006381333931", mpn="M-1", image=IMAGE))
    (outcome,) = await apply(
        database, upsert(1, description=None, gtin=None, mpn=None, image=None, specifications={})
    )
    assert outcome.action is ImportAction.UNCHANGED
    assert fetch(clean_tables, "SELECT gtin, mpn, description FROM products") == [
        ("4006381333931", "M-1", "Plain text")
    ]
    assert fetch(clean_tables, "SELECT count(*) FROM product_images") == [(1,)]
    assert fetch(clean_tables, "SELECT count(*) FROM product_specs") == [(1,)]


async def test_an_update_with_several_changes_writes_one_price_history_row(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1))
    later = T0 + timedelta(hours=1)
    before = scalar(clean_tables, "SELECT clock_timestamp()")
    (outcome,) = await apply(
        database,
        upsert(1, name="Better", price_cents=90_000, specifications={"ram_gb": Decimal(32)}),
        now=later,
    )
    assert (outcome.action, outcome.price_changed) == (ImportAction.UPDATED, True)
    ((old, new, source, changed_at),) = fetch(
        clean_tables,
        "SELECT old_price_cents, new_price_cents, source, changed_at FROM price_history",
    )
    assert (old, new, source) == (100_000, 90_000, "feed")
    # the database's clock when the row was written under the lock, not the caller's `now`
    assert before <= changed_at <= scalar(clean_tables, "SELECT clock_timestamp()")
    assert fetch(clean_tables, "SELECT name FROM products") == [("Better",)]


async def test_the_product_being_updated_is_not_its_own_duplicate(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1, gtin="4006381333931", mpn="M-1"))
    (again,) = await apply(database, upsert(1, gtin="4006381333931", mpn="M-1", name="Renamed"))
    other_gtin, other_mpn = await apply(
        database, upsert(2, gtin="4006381333931"), upsert(3, mpn="M-1")
    )
    assert again.action is ImportAction.UPDATED
    assert (other_gtin.action, other_gtin.duplicate_kind) == (
        ImportAction.DUPLICATE,
        DuplicateKind.GTIN,
    )
    assert (other_mpn.action, other_mpn.duplicate_kind) == (
        ImportAction.DUPLICATE,
        DuplicateKind.BRAND_MPN,
    )
    assert other_gtin.matched_sku == "FEED-E1"
    assert fetch(clean_tables, "SELECT count(*) FROM products") == [(1,)]


async def test_a_missing_category_and_a_taken_sku_fail_only_their_rows(
    database: Database, clean_tables: Engine
) -> None:
    await apply(database, upsert(1, sku="SKU-A"))
    outcomes = await apply(
        database,
        upsert(2, category_slug="gone"),
        upsert(3, sku="SKU-A"),
        upsert(4),
    )
    assert [o.action for o in outcomes] == [
        ImportAction.FAILED,
        ImportAction.FAILED,
        ImportAction.CREATED,
    ]
    assert outcomes[1].matched_sku == "SKU-A"
    assert fetch(clean_tables, "SELECT count(*) FROM products") == [(2,)]
