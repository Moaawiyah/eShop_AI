"""AC-029 contract for the commerce endpoints: no response carries an exact stock count.

Every response (successes and 409 problems) is scanned for stock-related field names;
the cart exposes the availability category instead.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.commerce_support import (
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    place,
    seed_products,
)

pytestmark = pytest.mark.anyio
FORBIDDEN_KEYS = {"on_hand", "low_stock_threshold", "stock", "inventory", "available_quantity"}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis."""


def all_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in all_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in all_keys(v)}
    return set()


async def test_commerce_responses_carry_availability_categories_only(
    database_settings: Settings, session: AsyncSession
) -> None:
    seed: Seed = await seed_products(session)
    async with customer_client(database_settings) as (_, client):
        responses = [
            await client.put(f"/api/v1/cart/items/{seed.pricey}", json={"quantity": 3}),
            await client.put(f"/api/v1/cart/items/{seed.pricey}", json={"quantity": 4}),  # 409
            await client.put(f"/api/v1/cart/items/{seed.sold_out}", json={"quantity": 1}),  # 409
            await client.get("/api/v1/cart"),
            await client.put(f"/api/v1/me/wishlist/{seed.cheap}"),
            await client.get("/api/v1/me/wishlist"),
            await client.post(f"/api/v1/me/wishlist/{seed.sold_out}/move-to-cart"),  # 409
            await client.get("/api/v1/products/product-pricey"),
        ]
    for response in responses:
        body = response.json()
        assert not (all_keys(body) & FORBIDDEN_KEYS), response.request.url
    cart = responses[3].json()
    assert cart["lines"][0]["product"]["availability"] == "low_stock"
    assert {r.status_code for r in responses} == {200, 409}


async def test_order_responses_never_carry_stock_information(
    database_settings: Settings, session: AsyncSession
) -> None:
    seed: Seed = await seed_products(session)
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.pricey, 3)
        stale = await place(client, order_body(1))  # cart_changed
        await session.execute(
            text("UPDATE inventory_items SET on_hand = 1 WHERE product_id = :p"), {"p": seed.pricey}
        )
        await session.commit()
        short = await place(client, order_body(3 * 2500))  # out_of_stock
        await session.execute(
            text("UPDATE inventory_items SET on_hand = 3 WHERE product_id = :p"), {"p": seed.pricey}
        )
        await session.commit()
        paid = await place(client, order_body(3 * 2500))
        number = paid.json()["order_number"]
        later = [
            await client.get("/api/v1/orders"),
            await client.get(f"/api/v1/orders/{number}"),
            await client.get("/api/v1/me/addresses"),
            await client.post(f"/api/v1/orders/{number}/cancel"),
            await client.get("/api/v1/orders/ES-0000000000"),  # 404 problem
        ]
    assert [r.status_code for r in (stale, short, paid)] == [409, 409, 201]
    for response in later:
        assert not (all_keys(response.json()) & FORBIDDEN_KEYS)
    for response in (stale, short, paid):
        assert not (all_keys(response.json()) & FORBIDDEN_KEYS)
    assert not any(ch.isdigit() for ch in short.json()["detail"])
