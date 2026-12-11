"""Dashboard KPIs (SHOP-045, FR-ADM-012): metric definitions, boundaries, low stock, access."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.admin.dashboard import build_dashboard
from app.modules.inventory import InventoryService
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.catalog_factories import add_category, add_product

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
_numbers = itertools.count(1)


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """The API tests need Redis for sessions."""


def insert_order(engine: Engine, status: str, total: int, created: datetime) -> None:
    n = next(_numbers)
    with engine.begin() as conn:
        user = conn.execute(text("SELECT id FROM users WHERE email = 'buyer@example.com'")).scalar()
        if user is None:
            user = conn.execute(
                text(
                    "INSERT INTO users (email, display_name, password_hash)"
                    " VALUES ('buyer@example.com', 'U', :h) RETURNING id"
                ),
                {"h": "x" * 30},
            ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO orders (order_number, user_id, status, subtotal_cents, shipping_cents,"
                " total_cents, shipping_address, shipping_method, idempotency_key, request_hash,"
                " created_at) VALUES (:num, :u, :s, :sub, 100, :t, '{}'::jsonb, 'standard',"
                " :key, :hash, :c)"
            ),
            {
                "num": f"ES-{n:010d}",
                "u": user,
                "s": status,
                "sub": total - 100,
                "t": total,
                "key": f"{n:016d}",
                "hash": "0" * 64,
                "c": created,
            },
        )


def count_audit(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM audit_events WHERE action LIKE 'dashboard%'")
            ).scalar_one()
        )


async def test_an_empty_database_gives_zeros(session: AsyncSession) -> None:
    result = await build_dashboard(session, "30d", NOW)
    assert (result.revenue_cents, result.order_count, result.average_order_value_cents) == (0, 0, 0)
    assert result.excluded_orders.model_dump() == dict.fromkeys(
        ("pending_payment", "payment_failed", "cancelled", "refunded"), 0
    )
    assert len(result.daily) == 30
    assert all(p.revenue_cents == 0 for p in result.daily)
    assert result.inventory.urgent == []
    assert result.imports.model_dump() == {"status": "not_available", "available_from": "M5"}


async def test_only_revenue_statuses_are_summed_and_the_rest_counted(
    session: AsyncSession, clean_tables: Engine
) -> None:
    amounts = {
        "paid": 1000,
        "processing": 2000,
        "shipped": 3000,
        "delivered": 4001,
        "pending_payment": 500,
        "payment_failed": 600,
        "cancelled": 700,
        "refunded": 800,
    }
    for status, cents in amounts.items():
        insert_order(clean_tables, status, cents, NOW)
    insert_order(clean_tables, "cancelled", 900, NOW)
    result = await build_dashboard(session, "7d", NOW)
    assert result.revenue_cents == 10001
    assert result.order_count == 4
    assert result.average_order_value_cents == 2500  # 10001 // 4, rounded down
    assert result.excluded_orders.model_dump() == {
        "pending_payment": 1,
        "payment_failed": 1,
        "cancelled": 2,
        "refunded": 1,
    }
    assert result.daily[-1].date == date(2026, 12, 10)
    assert (result.daily[-1].revenue_cents, result.daily[-1].order_count) == (10001, 4)


async def test_period_boundaries_are_utc_calendar_days(
    session: AsyncSession, clean_tables: Engine
) -> None:
    start = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)  # first day of a 7d window ending 12-10
    insert_order(clean_tables, "paid", 100, datetime(2026, 12, 3, 23, 59, 59, tzinfo=UTC))
    insert_order(clean_tables, "paid", 200, start)
    insert_order(clean_tables, "paid", 400, datetime(2026, 12, 10, 15, 0, tzinfo=UTC))
    insert_order(clean_tables, "paid", 800, datetime(2026, 12, 10, 15, 0, 1, tzinfo=UTC))
    seven = await build_dashboard(session, "7d", NOW)
    assert seven.window_start == start
    assert seven.revenue_cents == 600  # before the start and after `now` are out
    assert seven.daily[0].date == date(2026, 12, 4)
    thirty = await build_dashboard(session, "30d", NOW)
    assert thirty.revenue_cents == 700
    everything = await build_dashboard(session, "all", NOW)
    assert everything.window_start is None
    assert everything.revenue_cents == 700
    assert len(everything.daily) == 90


async def test_low_stock_counts_and_urgent_list_use_active_products_only(
    session: AsyncSession,
) -> None:
    category = await add_category(session)
    spec = [  # name, status, on_hand, threshold
        ("a", "active", 0, 5),
        ("b", "active", 2, 5),
        ("c", "active", 5, 5),
        ("d", "active", 6, 5),
        ("e", "archived", 0, 5),
        ("f", "draft", 1, 5),
    ]
    for name, status, on_hand, threshold in spec:
        product = await add_product(
            session, category, sku=f"S-{name}", slug=f"p-{name}", name=f"Item {name}", status=status
        )
        await InventoryService(session).set_stock(product.id, on_hand, threshold)
    await add_product(session, category, sku="S-g", slug="p-g", name="No stock row")
    await session.commit()
    inventory = (await build_dashboard(session, "30d", NOW)).inventory
    assert (inventory.low_stock_count, inventory.out_of_stock_count) == (2, 2)
    assert [(u.name, u.availability, u.on_hand) for u in inventory.urgent] == [
        ("Item a", "out_of_stock", 0),
        ("No stock row", "out_of_stock", 0),
        ("Item b", "low_stock", 2),
        ("Item c", "low_stock", 5),
    ]


async def test_the_endpoint_returns_kpis_and_validates_the_period(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _id):
        insert_order(clean_tables, "paid", 1234, datetime.now(UTC))
        response = await admin.get(f"{ADMIN}/dashboard")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["period"] == "30d"
        assert (body["revenue_cents"], body["order_count"]) == (1234, 1)
        assert body["imports"]["available_from"] == "M5"
        assert (await admin.get(f"{ADMIN}/dashboard", params={"period": "1y"})).status_code == 422
        everything = await admin.get(f"{ADMIN}/dashboard", params={"period": "all"})
        assert everything.json()["window_start"] is None
        assert count_audit(clean_tables) == 0
