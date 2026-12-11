"""Admin stock adjustments under real concurrency (SHOP-043, ARCHITECTURE 7.5).

Adjustments lock the inventory row `FOR UPDATE` like checkout and cancellation, so the ledger
always explains the stock: final quantity = initial quantity + the sum of every movement.
All requests go through the ASGI application on one pooled connection pool.
"""

from __future__ import annotations

import asyncio
from collections import Counter

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.commerce_support import (
    STANDARD_SHIPPING,
    add_to_cart,
    order_body,
    place,
    scalar,
    seed_products,
)
from tests.integration.test_checkout_concurrency import set_stock, signed_in_customers

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


def pooled(settings: Settings) -> Settings:
    return settings.model_copy(update={"database_pool_size": 25, "database_max_overflow": 25})


def stock(engine: Engine, product_id: int) -> int:
    sql = "SELECT on_hand FROM inventory_items WHERE product_id = :p"
    return int(scalar(engine, sql, p=product_id))


def ledger(engine: Engine, product_id: int) -> int:
    sql = "SELECT coalesce(sum(delta), 0) FROM inventory_movements WHERE product_id = :p"
    return int(scalar(engine, sql, p=product_id))


async def test_concurrent_adjustments_lose_no_update(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    set_stock(clean_tables, seed.cheap, 100)
    deltas = [(5, "received"), (3, "returned"), (-2, "damaged"), (7, "correction")] * 10
    async with signed_in(pooled(database_settings), clean_tables) as (_, admin, _):
        url = f"{ADMIN}/inventory/{seed.cheap}/adjustments"
        responses = await asyncio.gather(
            *(admin.post(url, json={"delta": d, "reason": r}) for d, r in deltas)
        )
    assert {r.status_code for r in responses} == {201}
    applied = sum(d for d, _ in deltas)
    assert stock(clean_tables, seed.cheap) == 100 + applied == 100 + 130
    assert ledger(clean_tables, seed.cheap) == applied
    assert scalar(clean_tables, "SELECT count(*) FROM audit_events") == len(deltas)
    assert len({r.json()["movement"]["id"] for r in responses}) == len(deltas)


async def test_concurrent_negative_adjustments_never_underflow(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    set_stock(clean_tables, seed.cheap, 10)
    async with signed_in(pooled(database_settings), clean_tables) as (_, admin, _):
        url = f"{ADMIN}/inventory/{seed.cheap}/adjustments"
        singles = await asyncio.gather(
            *(admin.post(url, json={"delta": -1, "reason": "lost"}) for _ in range(25))
        )
        assert Counter(r.status_code for r in singles) == {201: 10, 409: 15}
        assert {r.json()["code"] for r in singles if r.status_code == 409} == {
            "stock_would_be_negative"
        }
        assert stock(clean_tables, seed.cheap) == 0

        set_stock(clean_tables, seed.cheap, 10)
        triples = await asyncio.gather(
            *(admin.post(url, json={"delta": -3, "reason": "damaged"}) for _ in range(6))
        )
        assert Counter(r.status_code for r in triples) == {201: 3, 409: 3}
    assert stock(clean_tables, seed.cheap) == 1
    assert (
        scalar(clean_tables, "SELECT count(*) FROM audit_events") == 25 - 15 + 3
    )  # successes only
    assert scalar(clean_tables, "SELECT min(on_hand) FROM inventory_items") >= 0


async def test_adjustments_racing_with_checkout_keep_stock_consistent(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    start = 10
    set_stock(clean_tables, seed.cheap, start)
    buyers = 30
    settings = pooled(database_settings)
    total = 1000 + STANDARD_SHIPPING
    async with (
        signed_in_customers(settings, buyers) as clients,
        signed_in(settings, clean_tables) as (_, admin, _),
    ):
        await asyncio.gather(*(add_to_cart(c, seed.cheap, 1) for c in clients))
        url = f"{ADMIN}/inventory/{seed.cheap}/adjustments"
        plan = [(1, "received")] * 12 + [(-1, "damaged")] * 12
        results = await asyncio.gather(
            *(place(c, order_body(total)) for c in clients),
            *(admin.post(url, json={"delta": d, "reason": r}) for d, r in plan),
        )
    orders, adjusted = results[:buyers], results[buyers:]
    sold = sum(1 for r in orders if r.status_code == 201)
    assert {r.status_code for r in orders} <= {201, 409}
    assert {r.status_code for r in adjusted} <= {201, 409}
    applied = sum(d for (d, _), r in zip(plan, adjusted, strict=True) if r.status_code == 201)
    final = stock(clean_tables, seed.cheap)
    assert final >= 0
    assert final == start + applied - sold  # no lost update, no oversell
    assert start + ledger(clean_tables, seed.cheap) == final  # the movements explain the stock
    assert scalar(clean_tables, "SELECT count(*) FROM orders WHERE status = 'paid'") == sold
    assert sold <= start + sum(d for d, _ in plan if d > 0)
