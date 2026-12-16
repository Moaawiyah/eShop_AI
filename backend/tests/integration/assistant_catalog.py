"""A small deterministic catalog for assistant tests: known prices, RAM, ratings and stock."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import build_search_text
from app.modules.catalog.models import Brand, Product, ProductImage, ProductSpec
from app.modules.inventory import InventoryService
from tests.integration.catalog_factories import add_attribute, add_category


@dataclass(frozen=True)
class Item:
    slug: str
    name: str
    brand: str
    category: str
    price: int
    ram: int | None
    stock: int | None
    rating: float | None
    votes: int
    status: str = "active"
    description: str = "A solid choice."
    threshold: int = 5


ITEMS = (
    Item("vexel-strider", "Vexel Strider", "vexel", "laptops", 150_000, 16, 48173, 4.5, 10),
    Item(
        "lumora-aero", "Lumora Aero", "lumora", "laptops", 90_000, 8, 6113, 4.0, 4, threshold=17771
    ),
    Item("vexel-air", "Vexel Air", "vexel", "laptops", 70_000, 8, 29411, 3.5, 6),
    Item("lumora-pro", "Lumora Pro", "lumora", "laptops", 120_000, 32, 13037, 4.8, 12),
    Item("nova-slate", "Nova Slate", "nova", "laptops", 60_000, 4, 9091, None, 0),
    Item("vexel-brick", "Vexel Brick", "vexel", "laptops", 110_000, 16, 0, 4.9, 20),
    Item("old-model", "Old Model", "vexel", "laptops", 50_000, 8, 9, 4.0, 3, "archived"),
    Item("draft-model", "Draft Model", "lumora", "laptops", 40_000, 8, 9, None, 0, "draft"),
    Item("vexel-buds", "Vexel Buds", "vexel", "headphones", 5_000, None, 8, 4.2, 5),
    Item("lumora-pods", "Lumora Pods", "lumora", "headphones", 7_000, None, 8, None, 0),
)
ACTIVE = {i.slug: i for i in ITEMS if i.status == "active"}
STOCK_NUMBERS = {
    "48173",
    "6113",
    "17771",
    "29411",
    "13037",
    "9091",
}  # exact quantities that must never reach a response


async def build_assistant_catalog(session: AsyncSession, extra: tuple[Item, ...] = ()) -> None:
    computers = await add_category(session, "computers")
    laptops = await add_category(session, "laptops", computers)
    audio = await add_category(session, "audio")
    headphones = await add_category(session, "headphones", audio)
    categories = {"laptops": laptops, "headphones": headphones}
    ram = await add_attribute(session, computers, "ram_gb", "numeric")
    ram.unit = "GB"
    brands = {
        slug: Brand(slug=slug, name=slug.title()) for slug in ("vexel", "lumora", "nova", "evil")
    }
    session.add_all(brands.values())
    await session.flush()
    inventory = InventoryService(session)
    for number, item in enumerate((*ITEMS, *extra), start=1):
        product = Product(
            sku=f"AST-{number}",
            slug=item.slug,
            name=item.name,
            category_id=categories[item.category].id,
            brand_id=brands[item.brand].id,
            status=item.status,
            price_cents=item.price,
            source="demo",
            external_id=item.slug,
            description=item.description,
            rating_count=item.votes,
            rating_average=Decimal(str(item.rating)) if item.rating else None,
            search_text=build_search_text(
                item.name, item.brand.title(), f"AST-{number}", None, [item.category]
            ),
        )
        session.add(product)
        await session.flush()
        if item.ram is not None:
            session.add(
                ProductSpec(
                    product_id=product.id, attribute_id=ram.id, value_numeric=Decimal(item.ram)
                )
            )
        session.add(
            ProductImage(
                product_id=product.id,
                storage_key=f"demo/{item.slug}.svg",
                license="CC0-1.0",
                attribution="test",
                alt_text=item.name,
                position=0,
            )
        )
        if item.stock is not None:
            await inventory.set_stock(product.id, item.stock, item.threshold)
    await session.commit()
