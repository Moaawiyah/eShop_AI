"""Products of the `realworld` catalog that still need simulated stock (SHOP-128)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product
from app.modules.inventory import InventoryService


async def unstocked_products(session: AsyncSession) -> list[tuple[int, str]]:
    """`(product_id, external_id)` of products without units and without any stock movement."""
    rows = (await session.execute(select(Product.id, Product.external_id))).all()
    untouched = await InventoryService(session).never_stocked([row.id for row in rows])
    return [(row.id, row.external_id) for row in rows if row.id in untouched]
