"""Fixtures for the sales analytics tests: orders with item snapshots, written through SQL."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.analytics import build_analytics, pick_granularity, resolve_window
from app.modules.admin.analytics_schemas import AnalyticsResponse, GranularityChoice
from app.modules.catalog.models import Category
from tests.integration.catalog_factories import add_category, add_product

TODAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
_numbers = itertools.count(1)
Line = tuple[int, str, str, int, int]  # product_id, sku, name snapshot, unit cents, quantity


def at(day: date, hour: int = 12, second: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 0, second, tzinfo=UTC)


def day_offset(offset: int) -> date:
    return TODAY - timedelta(days=offset)


def insert_order(engine: Engine, status: str, created: datetime, lines: list[Line]) -> int:
    """An order whose total is the sum of its lines plus 100 cents shipping."""
    n = next(_numbers)
    subtotal = sum(price * qty for _, _, _, price, qty in lines)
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
        order_id = conn.execute(
            text(
                "INSERT INTO orders (order_number, user_id, status, subtotal_cents, shipping_cents,"
                " total_cents, shipping_address, shipping_method, idempotency_key, request_hash,"
                " created_at) VALUES (:num, :u, :s, :sub, 100, :t, '{}'::jsonb, 'standard',"
                " :key, :hash, :c) RETURNING id"
            ),
            {
                "num": f"ES-{n:010d}",
                "u": user,
                "s": status,
                "sub": subtotal,
                "t": subtotal + 100,
                "key": f"{n:016d}",
                "hash": "0" * 64,
                "c": created,
            },
        ).scalar_one()
        for product_id, sku, name, price, qty in lines:
            conn.execute(
                text(
                    "INSERT INTO order_items (order_id, product_id, sku, product_name,"
                    " unit_price_cents, quantity, line_total_cents)"
                    " VALUES (:o, :p, :sku, :name, :price, :qty, :total)"
                ),
                {
                    "o": order_id,
                    "p": product_id,
                    "sku": sku,
                    "name": name,
                    "price": price,
                    "qty": qty,
                    "total": price * qty,
                },
            )
    return int(order_id)


async def analytics(
    session: AsyncSession,
    preset: str | None = None,
    start: date | None = None,
    end: date | None = None,
    *,
    granularity: GranularityChoice = "auto",
    top: int = 10,
    compare: bool = False,
) -> AnalyticsResponse:
    window = resolve_window(preset, start, end, TODAY)  # type: ignore[arg-type]
    return await build_analytics(
        session,
        window,
        pick_granularity(granularity, window.days),
        top=top,
        compare=compare,
        now=NOW,
    )


async def products(
    session: AsyncSession, count: int, category: Category | None = None
) -> list[int]:
    category = category or await add_category(session)
    made = [
        (await add_product(session, category, sku=f"S-{i}", slug=f"p-{i}", name=f"P{i}")).id
        for i in range(1, count + 1)
    ]
    await session.commit()
    return made
