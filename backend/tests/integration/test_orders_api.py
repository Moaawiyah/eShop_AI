"""Order history, detail, tracking and cancellation (SHOP-038; FR-ORD-004 to 006, AC-017/018)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.conftest import LogCapture
from tests.integration.commerce_support import (
    ORDERS,
    STANDARD_SHIPPING,
    Seed,
    add_to_cart,
    customer_client,
    order_body,
    paid_order,
    place,
    scalar,
    seed_products,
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


def set_status(engine: Engine, order_number: str, status: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE orders SET status = :s WHERE order_number = :n"),
            {"s": status, "n": order_number},
        )


async def test_history_is_newest_first_paginated_and_own(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, ada):
        numbers = [(await paid_order(ada, seed.cheap, 1))["order_number"] for _ in range(3)]
        async with customer_client(database_settings, "bob@example.com") as (_, bob):
            await paid_order(bob, seed.cheap, 1)
            bobs = (await bob.get(ORDERS)).json()
            assert bobs["pagination"]["total_items"] == 1
        first = await ada.get(ORDERS, params={"page_size": 2})
        assert first.headers["cache-control"] == "no-store"
        body = first.json()
        assert [o["order_number"] for o in body["items"]] == numbers[::-1][:2]
        assert body["pagination"] == {"page": 1, "page_size": 2, "total_items": 3, "total_pages": 2}
        second = (await ada.get(ORDERS, params={"page_size": 2, "page": 2})).json()
        assert [o["order_number"] for o in second["items"]] == [numbers[0]]
        summary = second["items"][0]
        assert (summary["status"], summary["item_count"], summary["total_cents"]) == (
            "paid",
            1,
            1599,
        )
        assert (await ada.get(ORDERS, params={"page": 9})).json()["items"] == []


@pytest.mark.parametrize(
    "params", [{"page": 0}, {"page_size": 0}, {"page_size": 51}, {"page": "x"}]
)
async def test_invalid_pagination_is_rejected(
    database_settings: Settings, seed: Seed, params: dict[str, object]
) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.get(ORDERS, params=params)).status_code == 422


async def test_an_empty_history(database_settings: Settings, seed: Seed) -> None:
    async with customer_client(database_settings) as (_, client):
        body = (await client.get(ORDERS)).json()
        assert body["items"] == []
        assert body["pagination"]["total_items"] == 0
        assert body["pagination"]["total_pages"] == 0


async def test_detail_shows_snapshots_and_a_simulated_timeline(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.cheap, 2, shipping_method="express")
        detail = (await client.get(f"{ORDERS}/{placed['order_number']}")).json()
    assert detail["order_number"] == placed["order_number"]
    assert detail["items"] == placed["items"]
    assert detail["tracking_number"] == placed["tracking_number"]
    assert detail["cancellable"] is True
    timeline = detail["timeline"]
    assert [(t["code"], t["occurred"], t["simulated"]) for t in timeline] == [
        ("pending_payment", True, False),
        ("paid", True, False),
        ("processing", False, True),
        ("shipped", False, True),
        ("out_for_delivery", False, True),
        ("delivered", False, True),
    ]
    paid_at = datetime.fromisoformat(timeline[1]["at"])
    estimates = [datetime.fromisoformat(t["at"]) for t in timeline[2:]]
    assert estimates == [paid_at + timedelta(hours=h) for h in (12, 24, 48, 60)]  # express
    assert detail["status"] == "paid"  # the projection never changes the status


async def test_a_failed_payment_has_no_projected_steps(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, client):
        await add_to_cart(client, seed.cheap, 1)
        placed = (
            await place(client, order_body(1000 + STANDARD_SHIPPING, payment_outcome="declined"))
        ).json()
        detail = (await client.get(f"{ORDERS}/{placed['order_number']}")).json()
    assert [t["code"] for t in detail["timeline"]] == ["pending_payment", "payment_failed"]
    assert not any(t["simulated"] for t in detail["timeline"])
    assert detail["cancellable"] is False


@pytest.mark.parametrize("number", ["ES-0000000000", "nope", "ES-" + "A" * 36])
async def test_unknown_orders_are_404(database_settings: Settings, seed: Seed, number: str) -> None:
    async with customer_client(database_settings) as (_, client):
        for call in (client.get(f"{ORDERS}/{number}"), client.post(f"{ORDERS}/{number}/cancel")):
            response = await call
            assert response.status_code == 404
            assert response.json()["code"] == "order_not_found"


async def test_cancelling_a_paid_order_restocks_in_one_transaction(
    database_settings: Settings, seed: Seed, clean_tables: Engine, log_capture: LogCapture
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.cheap, 2)
        assert stock(clean_tables, seed.cheap) == 48
        cancelled = await client.post(f"{ORDERS}/{placed['order_number']}/cancel")
        assert cancelled.status_code == 200
        body = cancelled.json()
        assert (body["status"], body["cancellable"]) == ("cancelled", False)
        assert [t["code"] for t in body["timeline"]] == ["pending_payment", "paid", "cancelled"]
        assert not any(t["simulated"] for t in body["timeline"])
        again = await client.post(f"{ORDERS}/{placed['order_number']}/cancel")
        assert again.status_code == 409
        assert again.json()["code"] == "invalid_transition"
    assert stock(clean_tables, seed.cheap) == 50  # restocked exactly once
    assert scalar(clean_tables, "SELECT sum(delta) FROM inventory_movements") == 0
    assert (
        scalar(
            clean_tables, "SELECT count(*) FROM inventory_movements WHERE reason = 'cancellation'"
        )
        == 1
    )
    assert scalar(clean_tables, "SELECT count(*) FROM order_status_events") == 3
    logged = [r for r in log_capture.records if r["event"].startswith("Order cancelled")]
    assert len(logged) == 1
    assert "Springfield" not in log_capture.text


async def test_cancelling_a_processing_order_restocks_too(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.pricey, 2, price=2500)
        set_status(clean_tables, placed["order_number"], "processing")  # an admin does this (M4)
        assert (await client.post(f"{ORDERS}/{placed['order_number']}/cancel")).status_code == 200
    assert stock(clean_tables, seed.pricey) == 3


@pytest.mark.parametrize(
    "status", ["shipped", "delivered", "refunded", "cancelled", "payment_failed"]
)
async def test_cancelling_is_refused_from_other_statuses(
    database_settings: Settings, seed: Seed, clean_tables: Engine, status: str
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.cheap, 2)
        set_status(clean_tables, placed["order_number"], status)
        refused = await client.post(f"{ORDERS}/{placed['order_number']}/cancel")
        assert refused.status_code == 409
        assert refused.json()["code"] == "invalid_transition"
    assert stock(clean_tables, seed.cheap) == 48  # nothing restocked


async def test_cancelling_a_pending_payment_order_needs_no_restock(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.cheap, 2)
        set_status(clean_tables, placed["order_number"], "pending_payment")
        assert (await client.post(f"{ORDERS}/{placed['order_number']}/cancel")).status_code == 200
    assert stock(clean_tables, seed.cheap) == 48


async def test_concurrent_cancellations_restock_once(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with customer_client(database_settings) as (_, client):
        placed = await paid_order(client, seed.cheap, 2)
        url = f"{ORDERS}/{placed['order_number']}/cancel"
        responses = await asyncio.gather(*(client.post(url) for _ in range(5)))
        assert sorted(r.status_code for r in responses) == [200, 409, 409, 409, 409]
    assert stock(clean_tables, seed.cheap) == 50


async def test_checkout_with_a_saved_address_copies_it_into_the_order(
    database_settings: Settings, seed: Seed
) -> None:
    async with customer_client(database_settings) as (_, client):
        saved = await client.post(
            "/api/v1/me/addresses",
            json={
                "full_name": "Grace Hopper",
                "line1": "9 Navy Way",
                "city": "Arlington",
                "postal_code": "22202",
                "country_code": "us",
            },
        )
        address_id = saved.json()["id"]
        await add_to_cart(client, seed.cheap, 1)
        body = {**order_body(1000 + STANDARD_SHIPPING), "address_id": address_id}
        del body["shipping_address"]
        placed = await place(client, body)
        assert placed.status_code == 201
        assert placed.json()["shipping_address"]["full_name"] == "Grace Hopper"
        assert placed.json()["shipping_address"]["country_code"] == "US"
        await client.patch(f"/api/v1/me/addresses/{address_id}", json={"line1": "1 New Road"})
        await client.delete(f"/api/v1/me/addresses/{address_id}")
        detail = (await client.get(f"{ORDERS}/{placed.json()['order_number']}")).json()
        assert detail["shipping_address"]["line1"] == "9 Navy Way"  # the order keeps its copy


@pytest.mark.parametrize("target", ["unknown", "foreign"])
async def test_checkout_with_someone_elses_or_an_unknown_address_is_404(
    database_settings: Settings, seed: Seed, clean_tables: Engine, target: str
) -> None:
    async with (
        customer_client(database_settings) as (_, ada),
        customer_client(database_settings, "bob@example.com") as (_, bob),
    ):
        address = {
            "full_name": "Bob",
            "line1": "2 Elm St",
            "city": "Austin",
            "postal_code": "73301",
            "country_code": "US",
        }
        bobs_id = (await bob.post("/api/v1/me/addresses", json=address)).json()["id"]
        await add_to_cart(ada, seed.cheap, 1)
        body = {
            **order_body(1000 + STANDARD_SHIPPING),
            "address_id": bobs_id if target == "foreign" else 999_999,
        }
        del body["shipping_address"]
        response = await place(ada, body)
        assert response.status_code == 404
        assert response.json()["code"] == "address_not_found"
    assert scalar(clean_tables, "SELECT count(*) FROM orders") == 0
