"""Cart changes against a running checkout (FR-CHK-005): they wait, nothing is lost."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.auth_support import running_app, sign_in
from tests.integration.checkout_race_support import done_or_blocked, paused_checkout
from tests.integration.commerce_support import (
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    place,
    scalar,
    seed_products,
    set_price,
)

pytestmark = pytest.mark.anyio
TOTAL = 2 * 1000 + STANDARD_SHIPPING
CART = "/api/v1/cart"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def quantities(cart: dict[str, Any]) -> dict[str, int]:
    return {line["product"]["slug"]: line["quantity"] for line in cart["lines"]}


@pytest.mark.parametrize(
    ("method", "path", "quantity", "after"),
    [
        ("PUT", "/items/{spare}", 1, {"product-spare": 1}),
        ("PUT", "/items/{cheap}", 5, {"product-cheap": 5}),
        ("DELETE", "/items/{cheap}", None, {}),
        ("POST", "/acknowledge-changes", None, {}),
        ("POST", "move-to-cart", None, {"product-spare": 1}),
    ],
    ids=["add", "update", "remove", "accept-prices", "wishlist-move"],
)
async def test_a_cart_change_waits_for_the_checkout_and_is_not_lost(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    quantity: int | None,
    after: dict[str, int],
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        url = CART + path.format(cheap=seed.cheap, spare=seed.spare)
        if path == "move-to-cart":
            wish = f"/api/v1/me/wishlist/{seed.spare}"
            assert (await client.put(wish)).status_code == 200
            url = f"{wish}/move-to-cart"
        async with paused_checkout(monkeypatch) as (paused, release):
            checkout = asyncio.create_task(place(client, order_body(TOTAL)))
            await paused.wait()
            body = {"json": {"quantity": quantity}} if quantity else {}
            change = asyncio.create_task(client.request(method, url, **body))
            state = await done_or_blocked(change, clean_tables)
            release.set()
            order, response = await asyncio.gather(checkout, change)
        assert state == "blocked"
        assert (order.status_code, response.status_code) == (201, 200)
        assert [(i["sku"], i["quantity"]) for i in order.json()["items"]] == [("SKU-cheap", 2)]
        assert quantities((await client.get(CART)).json()) == after


async def test_a_second_checkout_waits_and_then_finds_the_cart_empty(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        async with paused_checkout(monkeypatch) as (paused, release):
            first = asyncio.create_task(place(client, order_body(TOTAL)))
            await paused.wait()
            second = asyncio.create_task(place(client, order_body(TOTAL)))
            state = await done_or_blocked(second, clean_tables)
            release.set()
            winner, loser = await asyncio.gather(first, second)
        assert state == "blocked"
        assert (winner.status_code, loser.status_code) == (201, 409)
        assert loser.json()["code"] == "cart_empty"
    assert scalar(clean_tables, "SELECT count(*) FROM orders") == 1


async def test_a_sign_in_merge_waits_for_the_checkout(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        async with running_app(database_settings) as (_, other):
            await add_to_cart(other, seed.spare, 1)
            async with paused_checkout(monkeypatch) as (paused, release):
                checkout = asyncio.create_task(place(client, order_body(TOTAL)))
                await paused.wait()
                merge = asyncio.create_task(sign_in(other, "ada@example.com"))
                state = await done_or_blocked(merge, clean_tables)
                release.set()
                order, signed_in = await asyncio.gather(checkout, merge)
        assert state == "blocked"
        assert (order.status_code, signed_in.status_code) == (201, 200)
        assert quantities((await client.get(CART)).json()) == {"product-spare": 1}
    assert scalar(clean_tables, "SELECT count(*) FROM carts") == 1


async def test_an_add_racing_a_checkout_never_deadlocks_or_loses_the_line(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        previous: str | None = None
        for race in range(20):
            await add_to_cart(client, seed.cheap, 2)
            requests = [
                place(client, order_body(TOTAL)),
                client.put(f"{CART}/items/{seed.spare}", json={"quantity": 1}),
            ]
            if previous:  # an earlier order of the same product is cancelled at the same time
                requests.append(client.post(f"/api/v1/orders/{previous}/cancel"))
            order, added, *cancelled = await asyncio.gather(*requests)
            assert added.status_code == 200
            assert all(r.status_code == 200 for r in cancelled)
            left = quantities((await client.get(CART)).json())
            if order.status_code == 201:  # ordered first: the new line stays in the cart
                assert left == {"product-spare": 1}, f"race {race}"
                previous = order.json()["order_number"]
            else:  # added first: the confirmed total no longer matches, everything stays
                assert order.json()["code"] == "cart_changed"
                assert left == {"product-cheap": 2, "product-spare": 1}, f"race {race}"
                previous = None
            await client.delete(f"{CART}/items/{seed.cheap}")
            await client.delete(f"{CART}/items/{seed.spare}")


async def test_a_price_change_during_a_checkout_keeps_the_confirmed_price(
    database_settings: Settings,
    seed: Seed,
    session: AsyncSession,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        async with paused_checkout(monkeypatch) as (paused, release):
            checkout = asyncio.create_task(place(client, order_body(TOTAL)))
            await paused.wait()
            await set_price(session, seed.cheap, 1100)
            release.set()
            order = await checkout
        assert order.status_code == 201
        assert order.json()["total_cents"] == TOTAL
        assert order.json()["items"][0]["unit_price_cents"] == 1000


async def test_another_customers_cart_is_not_held_up(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with customer_client(database_settings) as (_, ada):
        await add_to_cart(ada, seed.cheap, 2)
        async with customer_client(database_settings, "bob@example.com") as (_, bob):
            async with paused_checkout(monkeypatch) as (paused, release):
                checkout = asyncio.create_task(place(ada, order_body(TOTAL)))
                await paused.wait()
                async with asyncio.timeout(10):  # would hang if Ada's lock covered Bob
                    await add_to_cart(bob, seed.cheap, 2)
                    assert (await place(bob, order_body(TOTAL))).status_code == 201
                    await add_to_cart(bob, seed.spare, 1)
                release.set()
                assert (await checkout).status_code == 201
            assert quantities((await bob.get(CART)).json()) == {"product-spare": 1}
    assert scalar(clean_tables, "SELECT count(*) FROM orders WHERE status = 'paid'") == 2


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
async def test_a_guest_change_survives_the_cart_being_removed_meanwhile(
    database_settings: Settings, seed: Seed, clean_tables: Engine, method: str
) -> None:
    """The cleanup job or a sign-in merge deletes the guest cart while a change waits."""
    async with running_app(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        with clean_tables.connect() as other:
            other.execute(text("DELETE FROM carts"))
            body = {"json": {"quantity": 1}} if method == "PUT" else {}
            change = asyncio.create_task(
                client.request(method, f"{CART}/items/{seed.spare}", **body)
            )
            state = await done_or_blocked(change, clean_tables)
            other.commit()
        response = await change
        assert state == "blocked"
        assert response.status_code == 200
        expected = {"product-spare": 1} if method == "PUT" else {}
        assert quantities(response.json()) == expected
