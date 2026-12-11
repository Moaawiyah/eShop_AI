"""Top products and category performance (SHOP-050, FR-ADM-013) plus the index check."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.analytics import trend_statement
from app.modules.orders.analytics_sales import product_statement
from tests.integration.analytics_support import (
    TODAY,
    analytics,
    at,
    day_offset,
    insert_order,
    products,
)
from tests.integration.catalog_factories import add_category, add_product

pytestmark = pytest.mark.anyio


def line(
    product_id: int, price: int, qty: int, name: str | None = None
) -> tuple[int, str, str, int, int]:
    return (product_id, f"S-{product_id}", name or f"P{product_id}", price, qty)


async def test_top_products_order_by_measure_then_the_other_then_id(
    session: AsyncSession, clean_tables: Engine
) -> None:
    a, b, c, d = await products(session, 4)
    insert_order(clean_tables, "paid", at(TODAY), [line(a, 500, 2), line(b, 1000, 1)])  # a=1000
    insert_order(clean_tables, "shipped", at(TODAY), [line(c, 250, 4), line(d, 100, 10)])
    # revenue: a=1000 b=1000 c=1000 d=1000 -> units decide, then product id
    result = await analytics(session, "7d")
    assert [p.product_id for p in result.top_products.by_revenue] == [d, c, a, b]
    assert [p.product_id for p in result.top_products.by_units] == [d, c, a, b]
    assert [(p.units, p.revenue_cents) for p in result.top_products.by_revenue] == [
        (10, 1000),
        (4, 1000),
        (2, 1000),
        (1, 1000),
    ]


async def test_revenue_and_units_rankings_differ_and_are_bounded(
    session: AsyncSession, clean_tables: Engine
) -> None:
    a, b, c = await products(session, 3)
    insert_order(
        clean_tables, "paid", at(TODAY), [line(a, 9000, 1), line(b, 10, 50), line(c, 1, 1)]
    )
    insert_order(clean_tables, "cancelled", at(TODAY), [line(c, 99999, 99)])  # excluded
    result = await analytics(session, "7d", top=2)
    assert [p.product_id for p in result.top_products.by_revenue] == [a, b]
    assert [p.product_id for p in result.top_products.by_units] == [b, a]  # a, c tie: revenue
    assert len(result.top_products.by_units) == 2


async def test_full_ties_break_on_the_lower_product_id(
    session: AsyncSession, clean_tables: Engine
) -> None:
    a, b = await products(session, 2)
    insert_order(clean_tables, "paid", at(TODAY), [line(b, 100, 3), line(a, 100, 3)])
    result = await analytics(session, "7d")
    assert [p.product_id for p in result.top_products.by_revenue] == [a, b]
    assert [p.product_id for p in result.top_products.by_units] == [a, b]


async def test_products_use_the_latest_order_line_snapshot_and_range_only(
    session: AsyncSession, clean_tables: Engine
) -> None:
    (a,) = await products(session, 1)
    insert_order(clean_tables, "paid", at(day_offset(3)), [line(a, 100, 1, "Old name")])
    insert_order(clean_tables, "paid", at(day_offset(1)), [line(a, 100, 1, "New name")])
    insert_order(clean_tables, "paid", at(day_offset(40)), [line(a, 100, 5, "Ancient")])  # outside
    with clean_tables.begin() as conn:
        conn.execute(text("UPDATE products SET name = 'Renamed since'"))
    (top,) = (await analytics(session, "7d")).top_products.by_revenue
    assert (top.name, top.units, top.revenue_cents) == ("New name", 2, 200)


async def test_categories_roll_up_to_the_top_level_and_follow_the_current_category(
    session: AsyncSession, clean_tables: Engine
) -> None:
    computers = await add_category(session, "computers")
    laptops = await add_category(session, "laptops", computers)
    gaming = await add_category(session, "gaming-laptops", laptops)
    audio = await add_category(session, "audio")
    (root_item,) = await products(session, 1, computers)
    deep = (await add_product(session, gaming, sku="S-9", slug="p-9", name="P9")).id
    moved = (await add_product(session, audio, sku="S-10", slug="p-10", name="P10")).id
    await session.commit()
    insert_order(clean_tables, "paid", at(TODAY), [line(root_item, 100, 1), line(deep, 200, 2)])
    insert_order(clean_tables, "delivered", at(TODAY), [line(deep, 200, 1), line(moved, 50, 1)])
    insert_order(clean_tables, "refunded", at(TODAY), [line(moved, 7000, 1)])  # excluded
    result = await analytics(session, "7d")
    assert [(c.name, c.revenue_cents, c.units, c.order_count) for c in result.categories] == [
        ("Computers", 700, 4, 2),  # root + subcategory + sub-subcategory items
        ("Audio", 50, 1, 1),
    ]
    with clean_tables.begin() as conn:  # the product changes category after purchase
        conn.execute(
            text("UPDATE products SET category_id = :c WHERE id = :p"),
            {"c": audio.id, "p": deep},
        )
    moved_result = await analytics(session, "7d")
    assert [(c.name, c.revenue_cents) for c in moved_result.categories] == [
        ("Audio", 650),
        ("Computers", 100),
    ]


def explain(engine: Engine, statement: object) -> str:
    compiled = statement.compile(  # type: ignore[attr-defined]
        dialect=engine.dialect, compile_kwargs={"literal_binds": True}
    )
    with engine.begin() as conn:
        return "\n".join(conn.execute(text(f"EXPLAIN {compiled}")).scalars().all())


def seed_a_year(engine: Engine, product_id: int) -> None:
    """4,000 orders over 400 days (mixed statuses, one line each), then fresh statistics."""
    with engine.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash)"
                " VALUES ('bulk@example.com', 'U', :h) RETURNING id"
            ),
            {"h": "x" * 30},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO orders (order_number, user_id, status, subtotal_cents, shipping_cents,"
                " total_cents, shipping_address, shipping_method, idempotency_key, request_hash,"
                " created_at) SELECT 'ES-' || lpad(g::text, 10, '0'), :u,"
                " (ARRAY['paid','delivered','cancelled','pending_payment'])[1 + g % 4],"
                " 1000, 100, 1100, '{}'::jsonb, 'standard', lpad(g::text, 16, '0'),"
                " repeat('0', 64), TIMESTAMPTZ '2026-12-11' - (g % 400) * interval '1 day'"
                " FROM generate_series(1, 4000) g"
            ),
            {"u": user},
        )
        conn.execute(
            text(
                "INSERT INTO order_items (order_id, product_id, sku, product_name,"
                " unit_price_cents, quantity, line_total_cents)"
                " SELECT id, :p, 'S-1', 'P1', 1000, 1, 1000 FROM orders"
            ),
            {"p": product_id},
        )
        conn.execute(text("ANALYZE orders"))
        conn.execute(text("ANALYZE order_items"))


async def test_the_order_queries_use_the_orders_and_items_indexes(
    session: AsyncSession, clean_tables: Engine
) -> None:
    (a,) = await products(session, 1)
    seed_a_year(clean_tables, a)
    start, end = at(day_offset(29), 0), datetime(2026, 12, 11, tzinfo=UTC)
    trend = explain(clean_tables, trend_statement(start, end, "day"))
    sales = explain(clean_tables, product_statement(start, end))
    # The range is always answered from an orders index (never a scan of the whole table); the
    # planner picks `ix_orders_created_at` or `ix_orders_status_created_at` by selectivity.
    for plan in (trend, sales):
        assert "Seq Scan on orders" not in plan
        assert "Index Scan using ix_orders_" in plan or "Bitmap Index Scan on ix_orders_" in plan
