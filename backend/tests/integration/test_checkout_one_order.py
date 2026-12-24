"""One paid order per cart (FR-CHK-005): checkouts of one cart under different keys."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.commerce_support import (
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    place,
    scalar,
    seed_products,
)

pytestmark = pytest.mark.anyio
TOTAL = 2 * 1000 + STANDARD_SHIPPING
RACES = 20


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def totals(engine: Engine, seed: Seed) -> tuple[int, int, int, int]:
    """Orders, payments, stock movements and remaining stock of the cheap product."""
    return (
        scalar(engine, "SELECT count(*) FROM orders"),
        scalar(engine, "SELECT count(*) FROM simulated_payments"),
        scalar(engine, "SELECT count(*) FROM inventory_movements"),
        scalar(engine, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=seed.cheap),
    )


async def test_two_keys_at_once_give_exactly_one_order(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    """Every round buys the same items again, so a later purchase is never blocked."""
    async with customer_client(database_settings) as (_, client):
        for race in range(1, RACES + 1):
            await add_to_cart(client, seed.cheap, 2)
            responses = await asyncio.gather(
                place(client, order_body(TOTAL)), place(client, order_body(TOTAL))
            )
            winner, loser = sorted(responses, key=lambda r: r.status_code)
            assert (winner.status_code, loser.status_code) == (201, 409), f"race {race}"
            assert winner.json()["status"] == "paid"
            assert loser.json()["code"] == "cart_empty"
            assert totals(clean_tables, seed) == (race, race, race, 50 - 2 * race)


async def test_a_declined_payment_keeps_the_cart_and_allows_a_retry(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        declined = await place(client, order_body(TOTAL, payment_outcome="declined"))
        assert declined.json()["status"] == "payment_failed"
        assert (await client.get("/api/v1/cart")).json()["item_count"] == 2
        retry = await place(client, order_body(TOTAL))
        assert (retry.status_code, retry.json()["status"]) == (201, "paid")
    assert totals(clean_tables, seed) == (2, 2, 1, 48)


async def test_a_confirmed_total_above_the_server_total_is_refused(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        response = await place(client, order_body(TOTAL + 1))
        assert (response.status_code, response.json()["code"]) == (409, "cart_changed")
        assert (await client.get("/api/v1/cart")).json()["item_count"] == 2
    assert totals(clean_tables, seed) == (0, 0, 0, 50)
