"""Checkout idempotency (SHOP-037; AC-016, FR-CHK-007): sequential and concurrent duplicates."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.orders.repository import OrdersRepository
from tests.integration.commerce_support import (
    ADDRESS,
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    place,
    scalar,
    seed_products,
    unique_key,
)

pytestmark = pytest.mark.anyio
TOTAL = 2 * 1000 + STANDARD_SHIPPING


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def orders_and_stock(engine: Engine, seed: Seed) -> tuple[int, int]:
    return (
        scalar(engine, "SELECT count(*) FROM orders"),
        scalar(engine, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=seed.cheap),
    )


async def test_a_repeated_submission_returns_the_original_order(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    key = unique_key()
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        first = await place(client, order_body(TOTAL), key)
        again = await place(client, order_body(TOTAL), key)
        assert (first.status_code, again.status_code) == (201, 200)
        assert again.json() == first.json()
        # The cart is empty by now: a replay must not depend on it (nor on price changes).
        third = await place(client, order_body(TOTAL), key)
        assert third.status_code == 200
        assert third.json()["order_number"] == first.json()["order_number"]
    assert orders_and_stock(clean_tables, seed) == (1, 48)  # stock decremented once
    assert scalar(clean_tables, "SELECT count(*) FROM simulated_payments") == 1


async def test_a_repeated_failed_payment_returns_the_same_failed_order(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    key = unique_key()
    body = order_body(TOTAL, payment_outcome="declined")
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        first, again = await place(client, body, key), await place(client, body, key)
        assert (first.status_code, again.status_code) == (201, 200)
        assert again.json() == first.json()
        assert again.json()["status"] == "payment_failed"
    assert scalar(clean_tables, "SELECT count(*) FROM simulated_payments") == 1


@pytest.mark.parametrize(
    "change",
    [
        {"shipping_address": {**ADDRESS, "line1": "2 Other Street"}},
        {"shipping_method": "express"},
        {"payment_outcome": "declined"},
        {"expected_total_cents": TOTAL + 1},
    ],
)
async def test_the_same_key_with_a_different_payload_is_a_conflict(
    database_settings: Settings, seed: Seed, clean_tables: Engine, change: dict[str, Any]
) -> None:
    key = unique_key()
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        assert (await place(client, order_body(TOTAL), key)).status_code == 201
        conflict = await place(client, order_body(TOTAL, **change), key)
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "idempotency_key_reused"
    assert orders_and_stock(clean_tables, seed) == (1, 48)


async def test_concurrent_identical_submissions_create_one_order(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    key = unique_key()
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        responses = await asyncio.gather(*(place(client, order_body(TOTAL), key) for _ in range(6)))
        assert sorted(r.status_code for r in responses) == [200] * 5 + [201]
        assert len({r.json()["order_number"] for r in responses}) == 1
    assert orders_and_stock(clean_tables, seed) == (1, 48)
    assert scalar(clean_tables, "SELECT count(*) FROM inventory_movements") == 1


async def test_the_unique_constraint_backstops_a_missed_lookup(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulate the race the advisory lock normally closes: the first lookup finds nothing
    although the order exists, so the insert hits `uq_orders_user_id_idempotency_key`; the
    service then returns the existing order instead of failing."""
    key = unique_key()
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        first = await place(client, order_body(TOTAL), key)
        await add_to_cart(
            client, seed.cheap, 2
        )  # lines exist again, so the flow reaches the insert
        original = OrdersRepository.by_key
        calls: list[int] = []

        async def blind_once(self: OrdersRepository, user_id: int, k: str) -> Any:
            calls.append(1)
            return None if len(calls) == 1 else await original(self, user_id, k)

        monkeypatch.setattr(OrdersRepository, "by_key", blind_once)
        second = await place(client, order_body(TOTAL), key)
        assert second.status_code == 200
        assert second.json()["order_number"] == first.json()["order_number"]
    assert orders_and_stock(clean_tables, seed)[0] == 1
