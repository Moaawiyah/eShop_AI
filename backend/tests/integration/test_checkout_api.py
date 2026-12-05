"""Checkout API against real PostgreSQL and Redis (SHOP-037; AC-012, AC-016, FR-CHK, FR-PAY)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.orders.domain import ORDER_NUMBER_PATTERN
from app.modules.payments import PaymentOutcome, PaymentResult
from tests.conftest import LogCapture
from tests.integration.auth_support import running_app
from tests.integration.commerce_support import (
    ADDRESS,
    ORDERS,
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    place,
    scalar,
    seed_products,
    set_price,
    set_status,
    unique_key,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def stock(engine: Engine, product_id: int) -> int:
    return int(
        scalar(engine, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=product_id)
    )


def count(engine: Engine, table: str) -> int:
    return int(scalar(engine, f"SELECT count(*) FROM {table}"))  # noqa: S608 - fixed test names


async def test_approved_payment_creates_a_paid_order_and_decrements_stock(
    database_settings: Settings, seed: Seed, clean_tables: Engine, log_capture: LogCapture
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        await add_to_cart(client, seed.pricey, 1)
        total = 2 * 1000 + 2500 + STANDARD_SHIPPING
        response = await place(client, order_body(total))
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        order = response.json()
        assert re.fullmatch(ORDER_NUMBER_PATTERN, order["order_number"])
        assert order["status"] == "paid"
        assert order["payment_outcome"] == "approved"
        assert (order["subtotal_cents"], order["shipping_cents"], order["total_cents"]) == (
            4500,
            STANDARD_SHIPPING,
            total,
        )
        assert order["tracking_number"].startswith("SIM")
        assert order["shipping_address"]["country_code"] == "US"
        assert {
            i["sku"]: (i["unit_price_cents"], i["quantity"], i["line_total_cents"])
            for i in order["items"]
        } == {
            "SKU-cheap": (1000, 2, 2000),
            "SKU-pricey": (2500, 1, 2500),
        }
        assert (await client.get("/api/v1/cart")).json()["lines"] == []  # cart cleared
    assert stock(clean_tables, seed.cheap) == 48
    assert stock(clean_tables, seed.pricey) == 2
    assert count(clean_tables, "inventory_movements") == 2
    assert scalar(clean_tables, "SELECT sum(delta) FROM inventory_movements") == -3
    assert (
        scalar(clean_tables, "SELECT string_agg(status, ',' ORDER BY id) FROM order_status_events")
        == "pending_payment,paid"
    )
    assert scalar(clean_tables, "SELECT outcome FROM simulated_payments") == "approved"
    assert scalar(clean_tables, "SELECT amount_cents FROM simulated_payments") == total
    placed = [r for r in log_capture.records if r["event"].startswith("Order placed")]
    assert len(placed) == 1
    assert "Springfield" not in log_capture.text
    assert "example.com" not in placed[0]["event"]


@pytest.mark.parametrize(
    ("outcome", "note"),
    [("declined", "declined"), ("processing_error", "could not be processed")],
)
async def test_failed_payment_keeps_stock_and_cart(
    database_settings: Settings, seed: Seed, clean_tables: Engine, outcome: str, note: str
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        response = await place(
            client, order_body(2000 + STANDARD_SHIPPING, payment_outcome=outcome)
        )
        assert response.status_code == 201
        order = response.json()
        assert order["status"] == "payment_failed"
        assert order["payment_outcome"] == outcome
        assert order["tracking_number"] is None
        assert (await client.get("/api/v1/cart")).json()["item_count"] == 2
    assert stock(clean_tables, seed.cheap) == 50
    assert count(clean_tables, "inventory_movements") == 0
    assert scalar(clean_tables, "SELECT outcome FROM simulated_payments") == outcome
    assert (
        scalar(clean_tables, "SELECT string_agg(status, ',' ORDER BY id) FROM order_status_events")
        == "pending_payment,payment_failed"
    )
    assert note in scalar(
        clean_tables, "SELECT note FROM order_status_events WHERE status = 'payment_failed'"
    )


async def test_the_customer_can_retry_after_a_failed_payment(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 1)
        total = 1000 + STANDARD_SHIPPING
        failed = await place(client, order_body(total, payment_outcome="declined"))
        paid = await place(client, order_body(total))
        assert (failed.json()["status"], paid.json()["status"]) == ("payment_failed", "paid")
        assert failed.json()["order_number"] != paid.json()["order_number"]
    assert count(clean_tables, "simulated_payments") == 2  # every attempt is recorded
    assert stock(clean_tables, seed.cheap) == 49


async def test_an_empty_cart_cannot_check_out(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        response = await place(client, order_body(STANDARD_SHIPPING))
        assert response.status_code == 409
        assert response.json()["code"] == "cart_empty"
    assert count(clean_tables, "orders") == 0


async def test_a_price_change_since_the_customer_confirmed_blocks_the_order(
    database_settings: Settings, seed: Seed, session: AsyncSession, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 2)
        await set_price(session, seed.cheap, 1100)
        stale = await place(client, order_body(2000 + STANDARD_SHIPPING))
        assert stale.status_code == 409
        assert stale.json()["code"] == "cart_changed"
        assert count(clean_tables, "orders") == 0
        assert count(clean_tables, "simulated_payments") == 0
        assert stock(clean_tables, seed.cheap) == 50
        retry = await place(client, order_body(2200 + STANDARD_SHIPPING))  # the new total
        assert retry.status_code == 201
        assert retry.json()["items"][0]["unit_price_cents"] == 1100  # current price (FR-CHK-003)


@pytest.mark.parametrize("cause", ["stock", "archived"])
async def test_unavailable_items_block_the_order_without_revealing_counts(
    database_settings: Settings,
    seed: Seed,
    session: AsyncSession,
    clean_tables: Engine,
    cause: str,
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.pricey, 3)
        if cause == "stock":
            await session.execute(
                text("UPDATE inventory_items SET on_hand = 2 WHERE product_id = :p"),
                {"p": seed.pricey},
            )
            await session.commit()
        else:
            await set_status(session, seed.pricey, "archived")
        response = await place(client, order_body(3 * 2500 + 0))  # free shipping above 5000
        assert response.status_code == 409
        problem = response.json()
        assert problem["code"] == "out_of_stock"
        assert not any(ch.isdigit() for ch in problem["detail"])
        assert (await client.get("/api/v1/cart")).json()["item_count"] == 3
    assert count(clean_tables, "orders") == 0
    assert count(clean_tables, "simulated_payments") == 0


@pytest.mark.parametrize(
    ("method", "quantity", "shipping"),
    [("standard", 4, 599), ("standard", 5, 0), ("express", 5, 1499), ("express", 1, 1499)],
)
async def test_shipping_rules_and_no_tax(
    database_settings: Settings, seed: Seed, method: str, quantity: int, shipping: int
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, quantity)
        subtotal = quantity * 1000
        if shipping:  # a total without shipping is stale: shipping is part of it
            wrong = await place(client, order_body(subtotal, shipping_method=method))
            assert wrong.json()["code"] == "cart_changed"
        order = (
            await place(client, order_body(subtotal + shipping, shipping_method=method))
        ).json()
        assert order["shipping_cents"] == shipping
        assert order["total_cents"] == subtotal + shipping  # no tax line
        assert order["shipping_method"] == method


@pytest.mark.parametrize(
    "mutation",
    [
        {"unit_price_cents": 1},
        {"total_cents": 1},
        {"items": [{"product_id": 1, "price_cents": 1}]},
        {"card_number": "4242424242424242"},
        {"cvv": "123"},
        {"shipping_address": {**ADDRESS, "card": "4242"}},
        {"shipping_address": {**ADDRESS, "country_code": "XX"}},
        {"shipping_address": {**ADDRESS, "full_name": ""}},
        {"shipping_method": "teleport"},
        {"payment_outcome": "maybe"},
        {"expected_total_cents": 1.5},
        {"expected_total_cents": "1599"},
        {"expected_total_cents": -1},
        {"address_id": 1},
    ],
)
async def test_invalid_or_price_carrying_bodies_are_rejected(
    database_settings: Settings, seed: Seed, clean_tables: Engine, mutation: dict[str, Any]
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 1)
        response = await place(client, {**order_body(1000 + STANDARD_SHIPPING), **mutation})
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"
    assert count(clean_tables, "orders") == 0


@pytest.mark.parametrize(
    "key", [None, "short", "x" * 65, "has space in the key!", "semi;colon;in;the;key"]
)
async def test_the_idempotency_key_header_is_required_and_validated(
    database_settings: Settings, seed: Seed, key: str | None
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 1)
        headers = {"Idempotency-Key": key} if key is not None else {}
        response = await client.post(
            ORDERS, json=order_body(1000 + STANDARD_SHIPPING), headers=headers
        )
        assert response.status_code == 422


async def test_guests_and_missing_csrf_are_refused(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, guest):
        await add_to_cart(guest, seed.cheap, 1)
        response = await place(guest, order_body(1000 + STANDARD_SHIPPING))
        assert response.status_code == 401
        assert response.json()["code"] == "not_authenticated"
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 1)
        client.auto_csrf = False
        refused = await place(client, order_body(1000 + STANDARD_SHIPPING))
        assert refused.status_code == 403
        assert refused.json()["code"] == "csrf_failed"
    assert count(clean_tables, "orders") == 0


async def test_checkout_uses_the_payment_port(database_settings: Settings, seed: Seed) -> None:
    class RecordingAuthorizer:
        calls: list[tuple[int, PaymentOutcome]] = []  # noqa: RUF012 - test double

        def authorize(
            self, amount_cents: int, outcome: PaymentOutcome, *, attempt_key: str = ""
        ) -> PaymentResult:
            self.calls.append((amount_cents, outcome))
            return PaymentResult(PaymentOutcome.DECLINED, "FAKE-REF")  # ignores the request

    async with customer_client(database_settings) as (app, client):
        app.state.payment_authorizer = RecordingAuthorizer()
        await add_to_cart(client, seed.cheap, 1)
        order = (await place(client, order_body(1000 + STANDARD_SHIPPING))).json()
    assert RecordingAuthorizer.calls == [(1000 + STANDARD_SHIPPING, PaymentOutcome.APPROVED)]
    assert order["status"] == "payment_failed"  # the port decided, not the request


async def test_orders_have_no_card_or_bank_columns(clean_tables: Engine) -> None:
    with clean_tables.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name IN ('orders', 'order_items', 'simulated_payments')"
            )
        )
        columns = {row[0] for row in rows}
    assert not {c for c in columns if re.search(r"card|cvv|cvc|pan|iban|bank|account", c)}


async def test_unique_keys_are_per_customer(database_settings: Settings, seed: Seed) -> None:
    key = unique_key()
    async with (
        customer_client(database_settings) as (_, ada),
        customer_client(database_settings, "bob@example.com") as (_, bob),
    ):
        await add_to_cart(ada, seed.cheap, 1)
        await add_to_cart(bob, seed.cheap, 1)
        body = order_body(1000 + STANDARD_SHIPPING)
        first, second = await place(ada, body, key), await place(bob, body, key)
        assert (first.status_code, second.status_code) == (201, 201)
        assert first.json()["order_number"] != second.json()["order_number"]
