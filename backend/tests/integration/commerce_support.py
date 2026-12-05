"""Helpers for cart, checkout and order tests: seeded products and signed-in customers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from sqlalchemy import update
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


@asynccontextmanager
async def customer_client(
    settings: Settings, email: str = "ada@example.com", **options: Any
) -> AsyncIterator[tuple[FastAPI, CsrfClient]]:
    """An app and a client signed in as a freshly registered customer."""
    async with running_app(settings, **options) as (app, client):
        assert (await register(client, email)).status_code == 202
        assert (await sign_in(client, email)).status_code == 200
        yield app, client
