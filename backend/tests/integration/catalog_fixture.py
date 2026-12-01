"""A compact catalog for API tests: three levels, every status and availability."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import build_search_text
from app.modules.catalog.models import Brand, Product, ProductImage, ProductReview, ProductSpec
from app.modules.inventory import InventoryService
from tests.integration.catalog_factories import add_attribute, add_category

# slug: (category, brand, status, price, list price, stock, created, specs, ratings)
PRODUCTS: dict[str, tuple[Any, ...]] = {
    "vexel-strider": (
        "gaming-laptops",
        "vexel",
        "active",
        150000,
        160000,
        (20, 5),
        datetime(2026, 1, 1, tzinfo=UTC),
        {"ram_gb": 16, "screen_size_in": "15.6", "gpu": "Arc X"},
        [5, 3],
    ),
    "lumora-aero": (
        "laptops",
        "lumora",
        "active",
        90000,
        None,
        (3, 5),
        datetime(2026, 2, 1, tzinfo=UTC),
        {"ram_gb": 8, "screen_size_in": 14},
        [],
    ),
    "vexel-buds": (
        "headphones",
        "vexel",
        "active",
        5000,
        None,
        (0, 5),
        datetime(2025, 12, 1, tzinfo=UTC),
        {"wireless": True},
        [2],
    ),
    "lumora-pods": (
        "headphones",
        "lumora",
        "active",
        7000,
        None,
        None,
        datetime(2025, 11, 1, tzinfo=UTC),
        {"wireless": False},
        [],
    ),
    "old-model": (
        "laptops",
        "vexel",
        "archived",
        50000,
        None,
        (9, 5),
        datetime(2024, 1, 1, tzinfo=UTC),
        {},
        [],
    ),
    "draft-model": (
        "laptops",
        "lumora",
        "draft",
        60000,
        None,
        (9, 5),
        datetime(2026, 3, 1, tzinfo=UTC),
        {},
        [],
    ),
}


async def build_catalog(session: AsyncSession) -> None:
    computers = await add_category(session, "computers")
    laptops = await add_category(session, "laptops", computers)
    gaming = await add_category(session, "gaming-laptops", laptops)
    audio = await add_category(session, "audio")
    headphones = await add_category(session, "headphones", audio)
    categories = {c.slug: c for c in (computers, laptops, gaming, audio, headphones)}
    attributes = {
        "ram_gb": await add_attribute(session, computers, "ram_gb", "numeric"),
        "screen_size_in": await add_attribute(session, laptops, "screen_size_in", "numeric"),
        "gpu": await add_attribute(session, gaming, "gpu", "text"),
        "wireless": await add_attribute(session, audio, "wireless", "boolean"),
    }
    attributes["ram_gb"].unit, attributes["screen_size_in"].unit = "GB", "in"
    brands = {slug: Brand(slug=slug, name=slug.title()) for slug in ("vexel", "lumora")}
    session.add_all(brands.values())
    await session.flush()
    inventory = InventoryService(session)
    for number, (slug, row) in enumerate(PRODUCTS.items(), start=1):
        category, brand, status, price, list_price, stock, created, specs, ratings = row
        product = Product(
            sku=f"SKU-{number}",
            slug=slug,
            name=slug.replace("-", " ").title(),
            category_id=categories[category].id,
            brand_id=brands[brand].id,
            status=status,
            price_cents=price,
            list_price_cents=list_price,
            source="test",
            external_id=slug,
            description=f"About {slug}.",
            created_at=created,
            rating_count=len(ratings),
            rating_average=Decimal(sum(ratings)) / len(ratings) if ratings else None,
            search_text=build_search_text(
                slug.replace("-", " ").title(),
                brand.title(),
                f"SKU-{number}",
                None,
                [str(v) for v in specs.values()],
            ),
        )
        session.add(product)
        await session.flush()
        for key, value in specs.items():
            column = {"numeric": "value_numeric", "text": "value_text", "boolean": "value_bool"}[
                attributes[key].data_type
            ]
            converted = Decimal(str(value)) if column == "value_numeric" else value
            session.add(
                ProductSpec(
                    product_id=product.id, attribute_id=attributes[key].id, **{column: converted}
                )
            )
        session.add(
            ProductImage(
                product_id=product.id,
                storage_key=f"demo/{slug}.svg",
                license="CC0-1.0",
                attribution="test",
                alt_text=slug,
                position=0,
            )
        )
        for index, rating in enumerate(ratings, start=1):
            session.add(
                ProductReview(
                    product_id=product.id,
                    author_display_name="Demo shopper",
                    rating=rating,
                    title=f"Review {index}",
                    body="Fine.",
                    is_demo=True,
                    source="test",
                    external_id=f"{slug}-{index}",
                    created_at=created.replace(day=index + 1),
                )
            )
        if stock is not None:
            await inventory.set_stock(product.id, *stock)
    await session.commit()
