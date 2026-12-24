"""Cart API against real PostgreSQL and Redis (SHOP-036; AC-010, AC-011, AC-029)."""

from __future__ import annotations

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.auth_support import register, running_app, sign_in
from tests.integration.commerce_support import (
    Seed,
    customer_client,
    seed_products,
    set_price,
    set_status,
)

pytestmark = pytest.mark.anyio
CART = "/api/v1/cart"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


async def put(client: httpx.AsyncClient, product_id: int, quantity: int) -> httpx.Response:
    return await client.put(f"{CART}/items/{product_id}", json={"quantity": quantity})


async def test_reading_a_cart_without_a_session_creates_nothing(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        response = await client.get(CART)
        assert response.status_code == 200
        assert response.json() == {
            "lines": [],
            "item_count": 0,
            "subtotal_cents": 0,
            "shipping_options": [],
        }
        assert "set-cookie" not in response.headers
        assert response.headers["cache-control"] == "no-store"
    with clean_tables.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM carts")).scalar_one() == 0


async def test_guest_cart_totals_are_server_side_integer_cents(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await put(client, seed.cheap, 2)).status_code == 200
        body = (await put(client, seed.pricey, 1)).json()
        assert body["item_count"] == 3
        assert body["subtotal_cents"] == 2 * 1000 + 2500
        by_slug = {line["product"]["slug"]: line for line in body["lines"]}
        line = by_slug["product-cheap"]
        assert line["line_total_cents"] == 2000
        assert line["product"]["unit_price_cents"] == 1000
        assert line["product"]["availability"] == "in_stock"
        assert line["notices"] == []
        assert (await client.get(CART)).json() == body  # the same cart is read back


async def test_setting_a_quantity_replaces_it(database_settings: Settings, seed: Seed) -> None:
    async with running_app(database_settings) as (_, client):
        await put(client, seed.cheap, 2)
        body = (await put(client, seed.cheap, 5)).json()
        assert [line["quantity"] for line in body["lines"]] == [5]
        assert body["subtotal_cents"] == 5000


@pytest.mark.parametrize("extra", [{"price_cents": 1}, {"unit_price_cents": 1}, {"total": 1}])
async def test_client_supplied_prices_are_rejected(
    database_settings: Settings, seed: Seed, extra: dict[str, int]
) -> None:
    async with running_app(database_settings) as (_, client):
        response = await client.put(f"{CART}/items/{seed.cheap}", json={"quantity": 1, **extra})
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"
        assert (await client.get(CART)).json()["lines"] == []


@pytest.mark.parametrize("quantity", [0, -1, 101, "2", 1.5, None])
async def test_invalid_quantities_are_rejected(
    database_settings: Settings, seed: Seed, quantity: object
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await put(client, seed.cheap, quantity)).status_code == 422  # type: ignore[arg-type]


async def test_quantity_above_the_per_item_maximum(database_settings: Settings, seed: Seed) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await put(client, seed.cheap, 10)).status_code == 200
        response = await put(client, seed.cheap, 11)
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_quantity"


async def test_quantity_above_stock_is_rejected_without_revealing_counts(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await put(client, seed.pricey, 3)).status_code == 200  # exactly the stock
        for product_id, quantity in ((seed.pricey, 4), (seed.sold_out, 1)):
            response = await put(client, product_id, quantity)
            assert response.status_code == 409
            problem = response.json()
            assert problem["code"] == "insufficient_stock"
            assert not any(ch.isdigit() for ch in problem["detail"])
        assert [line["quantity"] for line in (await client.get(CART)).json()["lines"]] == [3]


@pytest.mark.parametrize("which", ["archived", "unknown"])
async def test_only_active_products_can_be_added(
    database_settings: Settings, seed: Seed, which: str
) -> None:
    product_id = seed.archived if which == "archived" else 999_999
    async with running_app(database_settings) as (_, client):
        response = await put(client, product_id, 1)
        assert response.status_code == 404
        assert response.json()["code"] == "product_not_found"


async def test_remove_is_idempotent(database_settings: Settings, seed: Seed) -> None:
    async with running_app(database_settings) as (_, client):
        await put(client, seed.cheap, 2)
        await put(client, seed.spare, 1)
        body = (await client.delete(f"{CART}/items/{seed.cheap}")).json()
        assert [line["product"]["slug"] for line in body["lines"]] == ["product-spare"]
        again = await client.delete(f"{CART}/items/{seed.cheap}")
        assert again.status_code == 200
        assert again.json() == body


async def test_removing_a_line_leaves_other_customers_carts_alone(
    database_settings: Settings, seed: Seed
) -> None:
    async with (
        running_app(database_settings) as (_, first),
        running_app(database_settings) as (_, second),
    ):
        await put(first, seed.cheap, 2)
        await put(second, seed.cheap, 3)
        assert (await first.delete(f"{CART}/items/{seed.cheap}")).json()["lines"] == []
        assert [line["quantity"] for line in (await second.get(CART)).json()["lines"]] == [3]


async def test_removing_from_a_cart_that_does_not_exist(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, client):
        response = await client.delete(f"{CART}/items/{seed.cheap}")
        assert response.status_code == 200
        assert response.json()["lines"] == []


async def test_price_change_notice_until_acknowledged(
    database_settings: Settings, seed: Seed, session: AsyncSession
) -> None:
    async with running_app(database_settings) as (_, client):
        await put(client, seed.cheap, 2)
        await set_price(session, seed.cheap, 1200)
        body = (await client.get(CART)).json()
        line = body["lines"][0]
        assert body["subtotal_cents"] == 2400  # current prices, not the price when added
        assert line["notices"] == [
            {
                "code": "price_changed",
                "message": line["notices"][0]["message"],
                "previous_price_cents": 1000,
                "current_price_cents": 1200,
            }
        ]
        acknowledged = (await client.post(f"{CART}/acknowledge-changes")).json()
        assert acknowledged["lines"][0]["notices"] == []
        assert acknowledged["subtotal_cents"] == 2400


async def test_unavailable_and_stock_notices(
    database_settings: Settings, seed: Seed, session: AsyncSession
) -> None:
    async with running_app(database_settings) as (_, client):
        await put(client, seed.cheap, 1)
        await put(client, seed.pricey, 3)
        await set_status(session, seed.cheap, "archived")
        await session.execute(
            text("UPDATE inventory_items SET on_hand = 2 WHERE product_id = :p"), {"p": seed.pricey}
        )
        await session.commit()
        lines = {line["product"]["slug"]: line for line in (await client.get(CART)).json()["lines"]}
        assert [n["code"] for n in lines["product-cheap"]["notices"]] == ["unavailable"]
        assert [n["code"] for n in lines["product-pricey"]["notices"]] == ["availability_changed"]
        assert lines["product-pricey"]["product"]["availability"] == "low_stock"


async def test_unsafe_methods_need_a_csrf_token(database_settings: Settings, seed: Seed) -> None:
    async with running_app(database_settings) as (_, client):
        client.auto_csrf = False
        for method, url in (
            ("PUT", f"{CART}/items/{seed.cheap}"),
            ("DELETE", f"{CART}/items/{seed.cheap}"),
            ("POST", f"{CART}/acknowledge-changes"),
        ):
            response = await client.request(method, url, json={"quantity": 1})
            assert response.status_code == 403
            assert response.json()["code"] == "csrf_failed"


async def test_guests_cannot_see_each_others_carts(database_settings: Settings, seed: Seed) -> None:
    async with (
        running_app(database_settings) as (_, first),
        running_app(database_settings) as (_, second),
    ):
        await put(first, seed.cheap, 4)
        assert (await second.get(CART)).json()["lines"] == []
        await put(second, seed.spare, 1)
        lines = (await first.get(CART)).json()["lines"]
        assert [line["product"]["slug"] for line in lines] == ["product-cheap"]


async def test_customers_keep_their_cart_across_sessions_and_do_not_share_it(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, ada):
        await put(ada, seed.cheap, 2)
        async with customer_client(database_settings, "bob@example.com") as (_, bob):
            assert (await bob.get(CART)).json()["lines"] == []
        async with running_app(database_settings) as (_, other_device):
            await sign_in(other_device)
            assert (await other_device.get(CART)).json()["item_count"] == 2


async def test_guest_cart_merges_into_the_customer_cart_on_sign_in(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, ada):
        await put(ada, seed.cheap, 9)
        await put(ada, seed.pricey, 1)
        async with running_app(database_settings) as (_, guest):
            await put(guest, seed.cheap, 4)  # 9 + 4 is capped at the maximum of 10
            await put(guest, seed.pricey, 3)  # 1 + 3 is capped at the stock of 3
            await put(guest, seed.spare, 2)  # only in the guest cart
            assert (await sign_in(guest)).status_code == 200
            merged = (await guest.get(CART)).json()
        quantities = {line["product"]["slug"]: line["quantity"] for line in merged["lines"]}
        assert quantities == {"product-cheap": 10, "product-pricey": 3, "product-spare": 2}
        assert len(merged["lines"]) == 3  # no duplicate lines
        assert merged["subtotal_cents"] == 10 * 1000 + 3 * 2500 + 2 * 1500
        assert (await ada.get(CART)).json() == merged
    with clean_tables.connect() as conn:
        counts = conn.execute(
            text("SELECT count(*) FILTER (WHERE guest_token_hash IS NOT NULL), count(*) FROM carts")
        ).one()
        assert tuple(counts) == (0, 1)  # the guest cart is gone


async def test_guest_cart_becomes_the_customer_cart_when_there_was_none(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, setup):
        await register(setup)
    async with running_app(database_settings) as (_, guest):
        await put(guest, seed.spare, 2)
        await sign_in(guest)
        lines = (await guest.get(CART)).json()["lines"]
        assert [(line["product"]["slug"], line["quantity"]) for line in lines] == [
            ("product-spare", 2)
        ]


async def test_guest_carts_stay_when_sign_in_fails(database_settings: Settings, seed: Seed) -> None:
    async with running_app(database_settings) as (_, setup):
        await register(setup)
    async with running_app(database_settings) as (_, guest):
        await put(guest, seed.spare, 2)
        assert (await sign_in(guest, password="wrong password here")).status_code == 401
        assert (await guest.get(CART)).json()["item_count"] == 2


ADDRESS = {
    "full_name": "Ada",
    "line1": "1 Main St",
    "city": "Springfield",
    "postal_code": "12345",
    "country_code": "US",
}


@pytest.mark.parametrize(
    ("quantity", "standard", "express"),
    [(4, 599, 1499), (5, 0, 1499), (6, 0, 1499)],  # below, at and over the 5000 threshold
)
async def test_shipping_options_follow_the_threshold_and_the_checkout_accepts_them(
    database_settings: Settings, seed: Seed, quantity: int, standard: int, express: int
) -> None:
    subtotal = quantity * 1000
    async with customer_client(database_settings) as (_, client):
        await put(client, seed.cheap, quantity)
        options = (await client.get(CART)).json()["shipping_options"]
        assert options == [
            {"method": "standard", "price_cents": standard, "total_cents": subtotal + standard},
            {"method": "express", "price_cents": express, "total_cents": subtotal + express},
        ]
        for number, chosen in enumerate(options):  # the advertised totals are accepted as is
            if number:
                await put(client, seed.cheap, quantity)  # the first order emptied the cart
            order = await client.post(
                "/api/v1/orders",
                json={
                    "shipping_address": ADDRESS,
                    "shipping_method": chosen["method"],
                    "payment_outcome": "approved",
                    "expected_total_cents": chosen["total_cents"],
                },
                headers={"Idempotency-Key": f"quote-key-{quantity}-{number}-padding"},
            )
            assert order.status_code == 201, order.text
            assert order.json()["total_cents"] == chosen["total_cents"]
            assert order.json()["shipping_cents"] == chosen["price_cents"]


async def test_an_empty_cart_has_no_shipping_options(
    database_settings: Settings, seed: Seed
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await client.get(CART)).json()["shipping_options"] == []
        await put(client, seed.cheap, 1)
        await client.delete(f"{CART}/items/{seed.cheap}")
        assert (await client.get(CART)).json()["shipping_options"] == []
