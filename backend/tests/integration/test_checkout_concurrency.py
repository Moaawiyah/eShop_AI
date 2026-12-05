"""Overselling prevention under real concurrency (SHOP-037; AC-015, NFR-REL-001, FR-CHK-007).

Many customers, each with an independent signed-in client (own cookie jar and database
session), submit orders at the same moment through the ASGI application on one connection
pool against the real PostgreSQL test database. Stock rows are locked `FOR UPDATE` in
ascending product order, so the outcome is deterministic: as many paid orders as there are
units, every other attempt is `out_of_stock`, and stock never goes below zero.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.main import create_app
from tests.integration.auth_support import (
    CHEAP_HASHER,
    CsrfClient,
    FakeClock,
    random_ip,
    register,
    sign_in,
)
from tests.integration.commerce_support import (
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    order_body,
    place,
    scalar,
    seed_products,
)

pytestmark = pytest.mark.anyio
CUSTOMERS = 50
UNITS = 10


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@asynccontextmanager
async def signed_in_customers(settings: Settings, count: int) -> AsyncIterator[list[CsrfClient]]:
    """`count` customers, each with its own client, sharing one application and pool."""
    pooled = settings.model_copy(update={"database_pool_size": 25, "database_max_overflow": 25})
    app = create_app(pooled, clock=FakeClock(), password_hasher=CHEAP_HASHER)
    async with AsyncExitStack() as stack:
        clients: list[CsrfClient] = []
        for _ in range(count):
            transport = httpx.ASGITransport(app=app, client=(random_ip(), 4321))
            client = CsrfClient(transport=transport, base_url="http://test")
            clients.append(await stack.enter_async_context(client))

        async def sign_up(number: int, client: CsrfClient) -> None:
            email = f"buyer{number}@example.com"
            assert (await register(client, email)).status_code == 202
            assert (await sign_in(client, email)).status_code == 200

        await asyncio.gather(*(sign_up(n, c) for n, c in enumerate(clients)))
        yield clients
    await app.state.database.dispose()
    await app.state.redis.close()


def set_stock(engine: Engine, product_id: int, units: int) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE inventory_items SET on_hand = :n WHERE product_id = :p"),
            {"n": units, "p": product_id},
        )


async def test_fifty_customers_compete_for_ten_units(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed: Seed = await seed_products(session)
    set_stock(clean_tables, seed.cheap, UNITS)
    total = 1000 + STANDARD_SHIPPING
    async with signed_in_customers(database_settings, CUSTOMERS) as clients:
        await asyncio.gather(*(add_to_cart(c, seed.cheap, 1) for c in clients))
        responses = await asyncio.gather(*(place(c, order_body(total)) for c in clients))

        outcomes = Counter(
            (r.status_code, r.json().get("code") or r.json()["status"]) for r in responses
        )
        assert outcomes == {(201, "paid"): UNITS, (409, "out_of_stock"): CUSTOMERS - UNITS}
        assert all(
            not any(ch.isdigit() for ch in r.json()["detail"])
            for r in responses
            if r.status_code == 409
        )

        carts = await asyncio.gather(*(c.get("/api/v1/cart") for c in clients))
        kept = [r.json()["item_count"] for r in carts]
        assert sorted(kept) == [0] * UNITS + [1] * (CUSTOMERS - UNITS)  # winners paid, others keep

    assert (
        scalar(
            clean_tables, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=seed.cheap
        )
        == 0
    )
    assert scalar(clean_tables, "SELECT count(*) FROM orders WHERE status = 'paid'") == UNITS
    assert scalar(clean_tables, "SELECT count(*) FROM orders") == UNITS  # losers wrote nothing
    assert scalar(clean_tables, "SELECT sum(delta) FROM inventory_movements") == -UNITS
    assert scalar(clean_tables, "SELECT count(*) FROM simulated_payments") == UNITS
    assert scalar(clean_tables, "SELECT min(on_hand) FROM inventory_items") >= 0
    assert scalar(clean_tables, "SELECT count(DISTINCT user_id) FROM orders") == UNITS


async def test_multi_line_carts_in_opposite_orders_do_not_deadlock(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed: Seed = await seed_products(session)
    set_stock(clean_tables, seed.cheap, UNITS)
    set_stock(clean_tables, seed.spare, UNITS)
    total = 1000 + 1500 + STANDARD_SHIPPING
    async with signed_in_customers(database_settings, 24) as clients:

        async def fill(number: int, client: CsrfClient) -> None:
            first, second = (seed.cheap, seed.spare) if number % 2 else (seed.spare, seed.cheap)
            await add_to_cart(client, first, 1)
            await add_to_cart(client, second, 1)

        await asyncio.gather(*(fill(n, c) for n, c in enumerate(clients)))
        responses = await asyncio.gather(*(place(c, order_body(total)) for c in clients))
        assert Counter(r.status_code for r in responses) == {201: UNITS, 409: 24 - UNITS}
        assert {r.json()["code"] for r in responses if r.status_code == 409} == {"out_of_stock"}
    assert (
        scalar(
            clean_tables,
            "SELECT max(on_hand) FROM inventory_items WHERE product_id IN (:a, :b)",
            a=seed.cheap,
            b=seed.spare,
        )
        == 0
    )
    assert scalar(clean_tables, "SELECT count(*) FROM orders WHERE status = 'paid'") == UNITS
