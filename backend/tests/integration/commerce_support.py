"""Helpers for cart, checkout and order tests: seeded products and signed-in customers."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2 as httpx
from fastapi import FastAPI
from sqlalchemy import Engine, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.catalog.models import Product
from app.modules.inventory import InventoryService
from tests.integration.auth_support import CsrfClient, register, running_app, sign_in
from tests.integration.catalog_factories import add_category, add_product


@dataclass(frozen=True)
class Seed:
    """Product IDs by role: cheap (stock 50), pricey (stock 3), sold_out, archived, spare."""

    cheap: int
    pricey: int
    sold_out: int
    archived: int
    spare: int


async def seed_products(session: AsyncSession) -> Seed:
    category = await add_category(session)
    spec = {
        "cheap": (1000, 50, "active"),
        "pricey": (2500, 3, "active"),
        "sold_out": (500, 0, "active"),
        "archived": (700, 10, "archived"),
        "spare": (1500, 20, "active"),
    }
    ids: dict[str, int] = {}
    for name, (price, stock, status) in spec.items():
        product = await add_product(
            session,
            category,
            sku=f"SKU-{name}",
            slug=f"product-{name.replace('_', '-')}",
            name=f"Product {name}",
            price_cents=price,
            status=status,
            external_id=name,
        )
        await InventoryService(session).set_stock(product.id, stock, 5)
        ids[name] = product.id
    await session.commit()
    return Seed(**ids)


async def set_price(session: AsyncSession, product_id: int, price_cents: int) -> None:
    await session.execute(
        update(Product).where(Product.id == product_id).values(price_cents=price_cents)
    )
    await session.commit()


async def set_status(session: AsyncSession, product_id: int, status: str) -> None:
    await session.execute(update(Product).where(Product.id == product_id).values(status=status))
    await session.commit()


ORDERS = "/api/v1/orders"
STANDARD_SHIPPING = 599
ADDRESS = {
    "full_name": "Ada Lovelace",
    "line1": "1 Example Street",
    "city": "Springfield",
    "postal_code": "12345",
    "country_code": "US",
}


def unique_key() -> str:
    return "key-" + secrets.token_hex(12)


def order_body(total: int, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "shipping_address": ADDRESS,
        "shipping_method": "standard",
        "payment_outcome": "approved",
        "expected_total_cents": total,
    }
    return {**body, **overrides}


async def place(
    client: httpx.AsyncClient, body: dict[str, Any], key: str | None = None
) -> httpx.Response:
    return await client.post(ORDERS, json=body, headers={"Idempotency-Key": key or unique_key()})


async def add_to_cart(client: httpx.AsyncClient, product_id: int, quantity: int) -> None:
    response = await client.put(f"/api/v1/cart/items/{product_id}", json={"quantity": quantity})
    assert response.status_code == 200, response.text


async def paid_order(
    client: httpx.AsyncClient,
    product_id: int,
    quantity: int = 2,
    price: int = 1000,
    **overrides: Any,
) -> dict[str, Any]:
    """Put `quantity` units in the cart and check out (standard shipping unless overridden)."""
    await add_to_cart(client, product_id, quantity)
    subtotal = quantity * price
    method = overrides.get("shipping_method", "standard")
    shipping = (
        0
        if method == "standard" and subtotal >= 5000
        else (STANDARD_SHIPPING if method == "standard" else 1499)
    )
    response = await place(client, order_body(subtotal + shipping, **overrides))
    assert response.status_code == 201, response.text
    order: dict[str, Any] = response.json()
    return order


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


@asynccontextmanager
async def customer_client(
    settings: Settings, email: str = "ada@example.com", **options: Any
) -> AsyncIterator[tuple[FastAPI, CsrfClient]]:
    """An app and a client signed in as a freshly registered customer."""
    async with running_app(settings, **options) as (app, client):
        assert (await register(client, email)).status_code == 202
        assert (await sign_in(client, email)).status_code == 200
        yield app, client
