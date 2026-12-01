"""Minimal catalog rows for integration tests (application role, caller commits)."""

from __future__ import annotations

from itertools import count
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Brand, Category, CategoryAttribute, Product

_brand_numbers = count(1)


async def add_category(
    session: AsyncSession, slug: str = "laptops", parent: Category | None = None
) -> Category:
    category = Category(
        slug=slug,
        name=slug.title(),
        parent_id=parent.id if parent else None,
        depth=parent.depth + 1 if parent else 0,
    )
    session.add(category)
    await session.flush()
    return category


async def add_attribute(
    session: AsyncSession, category: Category, key: str = "ram_gb", data_type: str = "numeric"
) -> CategoryAttribute:
    attribute = CategoryAttribute(
        category_id=category.id,
        key=key,
        name=key,
        data_type=data_type,
        unit=None,
        filterable=True,
        comparable=True,
    )
    session.add(attribute)
    await session.flush()
    return attribute


async def add_product(session: AsyncSession, category: Category, **values: Any) -> Product:
    brand = values.pop("brand", None)
    if brand is None:
        brand = Brand(slug=f"brand-{next(_brand_numbers)}", name="Brand")
        session.add(brand)
        await session.flush()
    fields: dict[str, Any] = {
        "sku": "SKU-1",
        "slug": "product-1",
        "name": "Product 1",
        "price_cents": 1000,
        "status": "active",
        "source": "demo",
        "external_id": values.get("sku", "SKU-1"),
    }
    fields.update(values)
    product = Product(category_id=category.id, brand_id=brand.id, **fields)
    session.add(product)
    await session.flush()
    return product
