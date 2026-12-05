"""Wishlist API against real PostgreSQL and Redis (SHOP-036; FR-WISH-001, FR-WISH-002)."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.auth_support import running_app
from tests.integration.commerce_support import (
    Seed,
    customer_client,
    scalar,
    seed_products,
    set_status,
)

pytestmark = pytest.mark.anyio
WISH = "/api/v1/me/wishlist"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def slugs(body: dict[str, list[dict[str, dict[str, str]]]]) -> list[str]:
    return [item["product"]["slug"] for item in body["items"]]


async def test_add_list_and_remove(database_settings: Settings, seed: Seed) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.get(WISH)).json() == {"items": []}
        first = await client.put(f"{WISH}/{seed.cheap}")
        assert first.status_code == 200
        assert first.headers["cache-control"] == "no-store"
        again = await client.put(f"{WISH}/{seed.cheap}")  # idempotent
        assert slugs(again.json()) == ["product-cheap"]
        await client.put(f"{WISH}/{seed.spare}")
        listed = (await client.get(WISH)).json()
        assert slugs(listed) == ["product-spare", "product-cheap"]  # newest first
        item = listed["items"][1]["product"]
        assert item["unit_price_cents"] == 1000
        assert item["availability"] == "in_stock"
        removed = await client.delete(f"{WISH}/{seed.spare}")
        assert slugs(removed.json()) == ["product-cheap"]
        assert (await client.delete(f"{WISH}/{seed.spare}")).status_code == 200


async def test_only_active_products_can_be_added_and_inactive_ones_are_hidden(
    database_settings: Settings, seed: Seed, session: AsyncSession
) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.put(f"{WISH}/{seed.archived}")).status_code == 404
        assert (await client.put(f"{WISH}/999999")).status_code == 404
        await client.put(f"{WISH}/{seed.cheap}")
        await set_status(session, seed.cheap, "archived")
        assert (await client.get(WISH)).json() == {"items": []}


async def test_move_to_cart_moves_one_unit_and_removes_the_entry(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, client):
        await client.put(f"{WISH}/{seed.cheap}")
        await client.put(f"{WISH}/{seed.spare}")
        await client.put(f"/api/v1/cart/items/{seed.spare}", json={"quantity": 4})
        moved = await client.post(f"{WISH}/{seed.cheap}/move-to-cart")
        assert moved.status_code == 200
        assert moved.json()["item_count"] == 5
        again = await client.post(f"{WISH}/{seed.spare}/move-to-cart")  # already in the cart
        quantities = {line["product"]["slug"]: line["quantity"] for line in again.json()["lines"]}
        assert quantities == {"product-cheap": 1, "product-spare": 4}
        assert (await client.get(WISH)).json() == {"items": []}


async def test_move_to_cart_keeps_the_entry_when_it_cannot_be_added(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, client):
        await client.put(f"{WISH}/{seed.sold_out}")
        response = await client.post(f"{WISH}/{seed.sold_out}/move-to-cart")
        assert response.status_code == 409
        assert response.json()["code"] == "insufficient_stock"
        assert slugs((await client.get(WISH)).json()) == ["product-sold-out"]
        assert (await client.get("/api/v1/cart")).json()["lines"] == []


async def test_wishlists_are_per_customer(database_settings: Settings, seed: Seed) -> None:
    async with customer_client(database_settings) as (_, ada):
        await ada.put(f"{WISH}/{seed.cheap}")
        async with customer_client(database_settings, "bob@example.com") as (_, bob):
            assert (await bob.get(WISH)).json() == {"items": []}
            await bob.delete(f"{WISH}/{seed.cheap}")  # affects only Bob's (empty) list
        assert slugs((await ada.get(WISH)).json()) == ["product-cheap"]


async def test_guests_get_401_and_unsafe_methods_need_csrf(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, guest):
        calls = (
            ("GET", WISH),
            ("PUT", f"{WISH}/{seed.cheap}"),
            ("DELETE", f"{WISH}/{seed.cheap}"),
            ("POST", f"{WISH}/{seed.cheap}/move-to-cart"),
        )
        for method, url in calls:
            response = await guest.request(method, url)
            assert response.status_code == 401, (method, url)
            assert response.json()["code"] == "not_authenticated"
        guest.auto_csrf = False
    async with customer_client(database_settings) as (_, client):
        client.auto_csrf = False
        response = await client.put(f"{WISH}/{seed.cheap}")
        assert response.status_code == 403
        assert response.json()["code"] == "csrf_failed"


async def test_the_wishlist_is_capped(database_settings: Settings, seed: Seed) -> None:
    small = database_settings.model_copy(update={"wishlist_max_items": 2})
    async with customer_client(small) as (_, client):
        assert (await client.put(f"{WISH}/{seed.cheap}")).status_code == 200
        assert (await client.put(f"{WISH}/{seed.spare}")).status_code == 200
        full = await client.put(f"{WISH}/{seed.pricey}")
        assert full.status_code == 409
        assert full.json()["code"] == "wishlist_full"
        assert (await client.put(f"{WISH}/{seed.cheap}")).status_code == 200  # already listed
        assert len((await client.get(WISH)).json()["items"]) == 2
        await client.delete(f"{WISH}/{seed.spare}")
        assert (await client.put(f"{WISH}/{seed.pricey}")).status_code == 200  # room again


async def test_the_cap_holds_under_concurrent_additions(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    small = database_settings.model_copy(update={"wishlist_max_items": 2})
    async with customer_client(small) as (_, client):
        ids = [seed.cheap, seed.spare, seed.pricey]
        responses = await asyncio.gather(*(client.put(f"{WISH}/{i}") for i in ids))
        assert sorted(r.status_code for r in responses) == [200, 200, 409]
    assert scalar(clean_tables, "SELECT count(*) FROM wishlist_items") == 2
