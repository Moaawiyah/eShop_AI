"""Object-level authorization sweep (SHOP-038; AC-018, NFR-SEC-005, SECURITY T-04).

Every customer endpoint answers 401 to guests and, for resources that belong to another
customer, 404 to the wrong customer (never 403, never the data). A completeness check walks
the application's routes so a new customer endpoint cannot be forgotten here.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.auth_support import running_app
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
ADDRESS = {
    "full_name": "Ada Lovelace",
    "line1": "1 Example Street",
    "city": "Springfield",
    "postal_code": "12345",
    "country_code": "US",
}
# Method, path template (as declared) and a request body where one is required.
CUSTOMER_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/api/v1/me", None),
    ("PATCH", "/api/v1/me", {"display_name": "X"}),
    ("GET", "/api/v1/me/addresses", None),
    ("POST", "/api/v1/me/addresses", ADDRESS),
    ("PATCH", "/api/v1/me/addresses/{address_id}", {"city": "X"}),
    ("DELETE", "/api/v1/me/addresses/{address_id}", None),
    ("GET", "/api/v1/me/wishlist", None),
    ("PUT", "/api/v1/me/wishlist/{product_id}", None),
    ("DELETE", "/api/v1/me/wishlist/{product_id}", None),
    ("POST", "/api/v1/me/wishlist/{product_id}/move-to-cart", None),
    ("GET", "/api/v1/orders", None),
    ("POST", "/api/v1/orders", {}),
    ("GET", "/api/v1/orders/{order_number}", None),
    ("POST", "/api/v1/orders/{order_number}/cancel", None),
    ("POST", "/api/v1/auth/password", {"current_password": "a", "new_password": "b"}),
    ("GET", "/api/v1/auth/sessions", None),
    ("DELETE", "/api/v1/auth/sessions/{public_id}", None),
    ("POST", "/api/v1/auth/sessions/revoke-others", None),
    ("GET", "/api/v1/auth/mfa", None),
    ("POST", "/api/v1/auth/mfa/enroll", {"password": "a"}),
    ("POST", "/api/v1/auth/mfa/confirm", {"code": "000000"}),
    ("POST", "/api/v1/auth/mfa/disable", {"password": "a", "code": "000000"}),
    ("POST", "/api/v1/auth/mfa/recovery-codes", {"code": "000000"}),
    ("POST", "/api/v1/auth/reauthenticate", {"password": "a"}),
    ("GET", "/api/v1/me/notifications", None),
    ("POST", "/api/v1/me/notifications/{notification_id}/read", None),
]


# Guest-or-public operations: no customer identity is required (cart is per session).
PUBLIC_OPERATIONS: set[tuple[str, str]] = {
    ("GET", "/api/v1/config/public-flags"),
    ("GET", "/api/v1/media/{key}"),  # product images: public, read-only (SHOP-062)
    ("GET", "/api/v1/auth/csrf"),
    ("GET", "/api/v1/auth/session"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/sign-in"),
    ("POST", "/api/v1/auth/sign-out"),
    ("POST", "/api/v1/auth/mfa/verify"),  # pre-authentication: needs the pending cookie
    ("POST", "/api/v1/auth/password-reset/request"),  # public, enumeration-safe, rate limited
    ("POST", "/api/v1/auth/password-reset/confirm"),  # public: authorized by the one-time token
    ("GET", "/api/v1/categories"),
    ("GET", "/api/v1/categories/{slug}"),
    ("GET", "/api/v1/products"),
    ("GET", "/api/v1/products/{slug}"),
    ("GET", "/api/v1/search"),
    ("GET", "/api/v1/cart"),
    ("PUT", "/api/v1/cart/items/{product_id}"),
    ("DELETE", "/api/v1/cart/items/{product_id}"),
    ("POST", "/api/v1/cart/acknowledge-changes"),
    # Shopping assistant (SHOP-067): public catalog tools only, per session (guests included).
    ("POST", "/api/v1/assistant/messages"),
    ("POST", "/api/v1/assistant/messages/stream"),  # SHOP-071: same checks, SSE reply
    ("DELETE", "/api/v1/assistant/conversations/{conversation_id}"),
}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


def declared_operations(app: FastAPI) -> set[tuple[str, str]]:
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    return {
        (method.upper(), path)
        for path, item in paths.items()
        if path.startswith("/api/v1/") and not path.startswith("/api/v1/admin/")  # see test_admin_*
        for method in item
        if method in {"get", "put", "post", "patch", "delete"}
    }


async def test_every_operation_is_classified_as_customer_or_public(
    database_settings: Settings,
) -> None:
    """A new endpoint fails here until it is added to the sweep or declared public."""
    async with running_app(database_settings) as (app, _):
        classified = {(m, p) for m, p, _ in CUSTOMER_ENDPOINTS} | PUBLIC_OPERATIONS
        assert declared_operations(app) == classified


async def test_guests_get_401_on_every_customer_endpoint(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, guest):
        await guest.get("/api/v1/auth/csrf")  # a guest session, so CSRF passes
        for method, template, body in CUSTOMER_ENDPOINTS:
            url = template.format(
                address_id=1,
                product_id=1,
                order_number="ES-0000000000",
                public_id="x",
                notification_id=1,
            )
            response = await guest.request(method, url, json=body)
            assert response.status_code == 401, (method, template)
            assert response.json()["code"] == "not_authenticated"
    async with running_app(database_settings) as (_, anonymous):
        anonymous.auto_csrf = False
        for method, template, _ in CUSTOMER_ENDPOINTS:
            if method == "GET":  # no session at all: reads are 401 as well
                url = template.format(
                    address_id=1,
                    product_id=1,
                    order_number="ES-0000000000",
                    public_id="x",
                    notification_id=1,
                )
                assert (await anonymous.get(url)).status_code == 401, template


async def test_another_customer_cannot_reach_a_customers_resources(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed: Seed = await seed_products(session)
    async with (
        customer_client(database_settings) as (_, ada),
        customer_client(database_settings, "bob@example.com") as (_, bob),
    ):
        order = await paid_order(ada, seed.cheap, 2)
        number = order["order_number"]
        address_id = (await ada.post("/api/v1/me/addresses", json=ADDRESS)).json()["id"]
        await ada.put(f"/api/v1/me/wishlist/{seed.spare}")
        await add_to_cart(ada, seed.pricey, 1)

        # Orders: detail and cancel are 404, the list is empty, and nothing changed.
        for response in (
            await bob.get(f"{ORDERS}/{number}"),
            await bob.post(f"{ORDERS}/{number}/cancel"),
        ):
            assert response.status_code == 404
            assert response.json()["code"] == "order_not_found"
            assert number not in response.text
        assert (await bob.get(ORDERS)).json()["items"] == []
        # Addresses: update, delete and checkout with the id are 404; the list is empty.
        url = f"/api/v1/me/addresses/{address_id}"
        assert (await bob.patch(url, json={"city": "Hacked"})).status_code == 404
        assert (await bob.delete(url)).status_code == 404
        assert (await bob.get("/api/v1/me/addresses")).json() == {"items": []}
        await add_to_cart(bob, seed.cheap, 1)
        stolen = {**order_body(1000 + STANDARD_SHIPPING), "address_id": address_id}
        del stolen["shipping_address"]
        assert (await place(bob, stolen)).status_code == 404
        # Wishlist and cart are per user: Bob sees none of Ada's entries.
        assert (await bob.get("/api/v1/me/wishlist")).json() == {"items": []}
        assert [
            line["product"]["slug"] for line in (await bob.get("/api/v1/cart")).json()["lines"]
        ] == ["product-cheap"]
        assert (await bob.delete(f"/api/v1/me/wishlist/{seed.spare}")).status_code == 200

        # Ada's data is untouched.
        assert (await ada.get(f"{ORDERS}/{number}")).json()["status"] == "paid"
        addresses = (await ada.get("/api/v1/me/addresses")).json()["items"]
        assert [a["city"] for a in addresses] == ["Springfield"]
        assert len((await ada.get("/api/v1/me/wishlist")).json()["items"]) == 1
        assert (await ada.get("/api/v1/cart")).json()["item_count"] == 1
    assert scalar(clean_tables, "SELECT count(*) FROM orders") == 1
    assert (
        scalar(
            clean_tables, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=seed.cheap
        )
        == 48
    )
    assert (
        scalar(clean_tables, "SELECT count(*) FROM order_status_events WHERE status = 'cancelled'")
        == 0
    )
