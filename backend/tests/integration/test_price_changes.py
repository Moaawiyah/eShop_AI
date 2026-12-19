"""Every writer of a product price records exactly one history row (AC-025, FR-IMP-010).

The paths are the back-office edit, the file import, the price synchronization, the approval of a
held change and the demo re-seed. Each test reads the stored rows, so a path that forgot the
history, wrote it twice or wrote it outside the price's transaction fails here.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, select, text

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogImportWriter, CatalogPriceSync, PriceChangedError
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.models import Product
from app.modules.catalog.seeding import CatalogSeeder
from tests.integration.admin_support import signed_in
from tests.integration.catalog_admin_support import (
    PRODUCTS,
    audit_rows,
    make_category,
    make_product,
)
from tests.integration.imports_support import fetch, make_catalog, scalar
from tests.integration.price_sync_support import (
    PRICES,
    SLOT,
    make_products,
    price_of,
    run_sync,
)
from tests.integration.test_catalog_import_writer import upsert

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings):  # type: ignore[no-untyped-def]
    database = Database(database_settings)
    yield database
    await database.dispose()


def rows(engine: Engine, product_id: int) -> list[tuple[Any, ...]]:
    """(old, new, source, actor, simulated) of a product, oldest first."""
    return fetch(
        engine,
        "SELECT old_price_cents, new_price_cents, source, actor_user_id, simulated "
        "FROM price_history WHERE product_id = :p ORDER BY id",
        p=product_id,
    )


def assert_unbroken(engine: Engine, product_id: int, first: int) -> None:
    """Each row starts at the price the previous one left, up to the product's price now."""
    expected = first
    for old, new, *_ in rows(engine, product_id):
        assert old == expected
        expected = new
    assert price_of(engine, product_id) == expected


async def test_an_admin_edit_records_one_row_with_actor_source_time_and_prices(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        assert rows(clean_tables, product["id"]) == []  # the first price is not a change
        before = scalar(clean_tables, "SELECT clock_timestamp()")
        response = await admin.patch(
            f"{PRODUCTS}/{product['id']}",
            json={"updated_at": product["updated_at"], "price_cents": 2500, "name": "Widget Pro"},
        )
        assert response.status_code == 200, response.text
        assert rows(clean_tables, product["id"]) == [(1999, 2500, "admin", admin_id, False)]
        changed_at = scalar(clean_tables, "SELECT changed_at FROM price_history")
        assert before <= changed_at <= scalar(clean_tables, "SELECT clock_timestamp()")
        assert price_of(clean_tables, product["id"]) == 2500
        (audit_entry,) = audit_rows(clean_tables, "product.update")
        assert audit_entry["changes"]["price_cents"] == {"before": 1999, "after": 2500}
        shown = await admin.get("/api/v1/admin/price-history", params={"product_id": product["id"]})
        assert shown.status_code == 200, shown.text
        (item,) = shown.json()["items"]
        assert (item["old_price_cents"], item["new_price_cents"], item["source"]) == (
            1999,
            2500,
            "admin",
        )
        assert "actor" not in shown.text  # the audit log is where staff identities are read


async def test_edits_that_keep_the_price_record_nothing(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        for body in ({"price_cents": 1999}, {"name": "Other"}, {"list_price_cents": 3000}):
            current = (await admin.get(url)).json()
            sent = await admin.patch(url, json={"updated_at": current["updated_at"], **body})
            assert sent.status_code == 200, sent.text
    assert rows(clean_tables, product["id"]) == []


async def test_a_retried_edit_is_refused_and_adds_no_second_row(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        body = {"updated_at": product["updated_at"], "price_cents": 2500}
        codes = [(await admin.patch(url, json=body)).status_code for _ in range(3)]
    assert codes == [200, 409, 409]
    assert rows(clean_tables, product["id"]) == [(1999, 2500, "admin", admin_id, False)]


async def test_concurrent_edits_of_one_version_apply_and_record_once(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        answers = await asyncio.gather(
            *(
                admin.patch(url, json={"updated_at": product["updated_at"], "price_cents": cents})
                for cents in (2100, 2200, 2300, 2400, 2500)
            )
        )
    assert sorted(a.status_code for a in answers) == [200, 409, 409, 409, 409]
    assert len(rows(clean_tables, product["id"])) == 1
    assert_unbroken(clean_tables, product["id"], 1999)


async def test_a_failure_rolls_back_the_price_and_its_history_together(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.platform import audit

    original = audit.record

    async def record_then_fail(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)  # flushes: the price and its history row are written
        raise RuntimeError("forced failure before the commit")

    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        body = {"updated_at": product["updated_at"], "price_cents": 2500}
        monkeypatch.setattr(audit, "record", record_then_fail)
        assert (await admin.patch(url, json=body)).status_code == 500
        assert price_of(clean_tables, product["id"]) == 1999
        assert rows(clean_tables, product["id"]) == []
        monkeypatch.undo()
        assert (await admin.patch(url, json=body)).status_code == 200  # the retry succeeds
    assert len(rows(clean_tables, product["id"])) == 1


async def test_a_history_row_that_cannot_be_stored_keeps_the_old_price(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.catalog import admin_products

    original = admin_products.record_price_change

    def with_unknown_actor(*args: Any, **kwargs: Any) -> bool:
        return original(*args, **{**kwargs, "actor_user_id": 999_999})  # violates the foreign key

    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        monkeypatch.setattr(admin_products, "record_price_change", with_unknown_actor)
        failed = await admin.patch(
            f"{PRODUCTS}/{product['id']}",
            json={"updated_at": product["updated_at"], "price_cents": 2500},
        )
    assert failed.status_code == 500
    assert price_of(clean_tables, product["id"]) == 1999
    assert rows(clean_tables, product["id"]) == []
    assert audit_rows(clean_tables, "product.update") == []


async def test_an_edit_waiting_for_a_price_sync_never_overwrites_it(
    database_settings: Settings, clean_tables: Engine, database: Database
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        async with database.session() as session:
            await CatalogPriceSync(session).apply_price(
                product["id"], 2100, source="simulator", simulated=True, now=NOW
            )
            await session.flush()  # the sync holds the row lock, uncommitted
            edit = asyncio.create_task(
                admin.patch(
                    f"{PRODUCTS}/{product['id']}",
                    json={"updated_at": product["updated_at"], "price_cents": 2500},
                )
            )
            await asyncio.sleep(0.3)
            assert not edit.done()
            await session.commit()
        assert (await edit).status_code == 409
    assert rows(clean_tables, product["id"]) == [(1999, 2100, "simulator", None, True)]
    assert_unbroken(clean_tables, product["id"], 1999)


async def test_a_sync_based_on_an_edited_price_changes_and_records_nothing(
    database_settings: Settings, clean_tables: Engine, database: Database
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        edited = await admin.patch(
            f"{PRODUCTS}/{product['id']}",
            json={"updated_at": product["updated_at"], "price_cents": 2500},
        )
        assert edited.status_code == 200
    async with database.session() as session:
        with pytest.raises(PriceChangedError):
            await CatalogPriceSync(session).apply_price(
                product["id"], 2100, source="s", simulated=True, now=NOW, expected_old=1999
            )
        await session.rollback()
    assert rows(clean_tables, product["id"]) == [(1999, 2500, "admin", admin_id, False)]


async def test_an_import_records_the_price_it_replaced_not_the_one_it_read_earlier(
    clean_tables: Engine, database: Database
) -> None:
    await make_catalog(database)
    async with database.session() as session:
        await CatalogImportWriter(session, "feed").apply([upsert(1)], NOW)
        await session.commit()
    async with database.session() as session:
        writer = CatalogImportWriter(session, "feed")
        await writer.plan([upsert(1, price_cents=90_000)])  # takes no lock
        # Held, or the weak identity map drops it and the stale copy this test needs is gone.
        stale = (await session.scalars(select(Product))).one()
        with clean_tables.begin() as conn:  # an administrator's edit commits in between
            conn.execute(text("UPDATE products SET price_cents = 95000"))
        assert stale.price_cents == 100_000
        (outcome,) = await writer.apply([upsert(1, price_cents=90_000)], NOW + timedelta(hours=1))
        await session.commit()
    assert outcome.price_changed
    product_id = scalar(clean_tables, "SELECT id FROM products")
    assert rows(clean_tables, product_id) == [(95_000, 90_000, "feed", None, False)]


async def test_repeating_an_import_records_one_row(
    clean_tables: Engine, database: Database
) -> None:
    await make_catalog(database)
    for n, cents in enumerate((100_000, 90_000, 90_000, 90_000)):
        async with database.session() as session:
            writer = CatalogImportWriter(session, "feed")
            await writer.apply([upsert(1, price_cents=cents)], NOW + timedelta(hours=n))
            await session.commit()
    product_id = scalar(clean_tables, "SELECT id FROM products")
    assert rows(clean_tables, product_id) == [(100_000, 90_000, "feed", None, False)]


async def test_concurrent_price_writers_leave_an_unbroken_history(
    clean_tables: Engine, database: Database
) -> None:
    ids = await make_products(database, {"A": 10_000})

    async def write(cents: int) -> bool:
        async with database.session() as session:
            changed = await CatalogPriceSync(session).apply_price(
                ids["A"], cents, source="s", simulated=True, now=NOW
            )
            await session.commit()
            return changed

    changed = await asyncio.gather(*(write(c) for c in (10_100, 10_100, 10_100, 10_200, 10_200)))
    assert len(rows(clean_tables, ids["A"])) == sum(changed)
    assert_unbroken(clean_tables, ids["A"], 10_000)


async def test_an_approval_records_who_approved_and_a_sync_records_nobody(
    database_settings: Settings, clean_tables: Engine, database: Database
) -> None:
    ids = await make_products(database, {"A": 10_000, "B": 20_000})
    await run_sync(database, {"A": 20_000, "B": 20_400}, SLOT)
    async with signed_in(database_settings, clean_tables, role="catalog_manager") as (
        _,
        manager,
        manager_id,
    ):
        (approval_id,) = [
            r[0] for r in fetch(clean_tables, "SELECT id FROM price_change_approvals")
        ]
        for _attempt in range(2):  # approving twice is a no-op
            done = await manager.post(f"{PRICES}/approvals/{approval_id}/approve")
            assert done.status_code == 200, done.text
    assert rows(clean_tables, ids["A"]) == [(10_000, 20_000, "simulator", manager_id, True)]
    assert rows(clean_tables, ids["B"]) == [(20_000, 20_400, "simulator", None, True)]


async def test_a_re_seed_that_restores_a_demo_price_records_it_once(
    clean_tables: Engine, database: Database
) -> None:
    full = load_demo_dataset()
    few = type(full)(full.categories, full.products[:3], full.schemas)

    async def seed() -> None:
        async with database.session() as session:
            await CatalogSeeder(session, few).seed()

    await seed()
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 0
    product_id, original = fetch(
        clean_tables, "SELECT id, price_cents FROM products ORDER BY id LIMIT 1"
    )[0]
    with clean_tables.begin() as conn:
        conn.execute(
            text("UPDATE products SET price_cents = 777, list_price_cents = NULL WHERE id = :p"),
            {"p": product_id},
        )
    await seed()
    await seed()
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 1
    assert rows(clean_tables, product_id) == [(777, original, "demo", None, False)]
