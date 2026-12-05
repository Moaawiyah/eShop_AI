"""AC-029 contract for the commerce endpoints: no response carries an exact stock count.

Every response (successes and 409 problems) is scanned for stock-related field names;
the cart exposes the availability category instead.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.commerce_support import Seed, customer_client, seed_products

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
