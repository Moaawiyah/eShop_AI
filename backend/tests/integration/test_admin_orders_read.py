"""Back-office order search, listing and detail (SHOP-044, FR-ADM-008): filters, paging, authz."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import running_app
from tests.integration.commerce_support import Seed, seed_products
from tests.integration.order_admin_support import ORDERS_URL, force_status, place_paid

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


async def test_list_search_filter_and_paginate(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    first = await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    bob = await place_paid(database_settings, seed.cheap, "bob@example.com", 1)
    force_status(clean_tables, first, "delivered")
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        body = (await admin.get(ORDERS_URL)).json()
        assert [o["order_number"] for o in body["items"]] == [bob, first]  # newest first
        assert body["items"][0]["customer"]["masked_email"] == "b***@example.com"
        assert body["pagination"]["total_items"] == 2
        by_email = (await admin.get(ORDERS_URL, params={"q": "ADA@example.com "})).json()
        assert [o["order_number"] for o in by_email["items"]] == [first]
        by_exact = (await admin.get(ORDERS_URL, params={"q": bob})).json()
        assert [o["order_number"] for o in by_exact["items"]] == [bob]
        by_prefix = (await admin.get(ORDERS_URL, params={"q": bob[:6].lower()})).json()
        assert bob in [o["order_number"] for o in by_prefix["items"]]
        for nothing in ("nobody@example.com", "bad@@", "x y", "ES"):
            found = (await admin.get(ORDERS_URL, params={"q": nothing})).json()
            assert found["items"] == []
            assert found["pagination"]["total_items"] == 0
        delivered = (await admin.get(ORDERS_URL, params={"status": "delivered"})).json()
        assert [o["order_number"] for o in delivered["items"]] == [first]
        future = await admin.get(ORDERS_URL, params={"from": "2999-01-01T00:00:00"})
        assert future.json()["items"] == []
        past = await admin.get(ORDERS_URL, params={"to": "2000-01-01T00:00:00Z"})
        assert past.json()["items"] == []
        window = await admin.get(
            ORDERS_URL, params={"from": "2000-01-01", "to": "2999-01-01", "status": "paid"}
        )
        assert [o["order_number"] for o in window.json()["items"]] == [bob]
        paged = (await admin.get(ORDERS_URL, params={"page_size": 1, "page": 2})).json()
        assert [o["order_number"] for o in paged["items"]] == [first]
        assert paged["pagination"]["total_pages"] == 2
        backwards = await admin.get(ORDERS_URL, params={"from": "2999-01-01", "to": "2000-01-01"})
        assert (backwards.status_code, backwards.json()["code"]) == (422, "invalid_time_range")
        assert (await admin.get(ORDERS_URL, params={"status": "bogus"})).status_code == 422


async def test_detail_shows_items_payment_attempts_timeline_and_tracking(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 2)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await admin.get(f"{ORDERS_URL}/{number}")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["customer"]["masked_email"] == "a***@example.com"
        assert body["items"][0]["quantity"] == 2
        assert body["shipping_address"]["city"] == "Springfield"
        assert [p["outcome"] for p in body["payments"]] == ["approved"]
        assert re.fullmatch(r"SIM\d{12}", body["tracking_number"])
        assert [t["code"] for t in body["timeline"] if t["occurred"]] == ["pending_payment", "paid"]
        assert body["allowed_transitions"] == ["cancelled", "processing"]
        assert not {"card", "cvv", "payment_outcome", "cancellable"} & set(body)
        unknown = await admin.get(f"{ORDERS_URL}/ES-0000000000")
        assert (unknown.status_code, unknown.json()["code"]) == (404, "order_not_found")


async def test_orders_routes_authorization(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    urls = [ORDERS_URL, f"{ORDERS_URL}/{number}"]
    async with running_app(database_settings) as (_, anonymous):
        anonymous.auto_csrf = False
        assert [(await anonymous.get(u)).status_code for u in urls] == [401, 401]
    async with signed_in(database_settings, clean_tables, "cust@example.com", role=None) as (
        _,
        customer,
        _,
    ):
        assert [(await customer.get(u)).status_code for u in urls] == [403, 403]
        post = await customer.post(f"{urls[1]}/transitions", json={"status": "processing"})
        assert post.status_code == 403
