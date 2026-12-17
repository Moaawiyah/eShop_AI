"""Devices with typed attributes for requirement tests: 5G phones, monitors, laptop weights."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import build_search_text
from app.modules.catalog.models import Brand, Category, Product, ProductSpec
from app.modules.inventory import InventoryService
from tests.integration.catalog_factories import add_attribute, add_category

# slug: (category, price_cents, specs)
PHONES = {
    "nova-five": ("smartphones", 50_000, {"has_5g": True}),
    "nova-four": ("smartphones", 30_000, {"has_5g": False}),
    "nova-edge": ("smartphones", 70_000, {"has_5g": True}),
}
MONITORS = {
    "vexel-view-27": ("monitors", 30_000, {"screen_size_in": 27, "refresh_rate_hz": 144}),
    "vexel-view-27b": ("monitors", 20_000, {"screen_size_in": 27, "refresh_rate_hz": 60}),
    "vexel-view-24": ("monitors", 15_000, {"screen_size_in": 24, "refresh_rate_hz": 144}),
}
LAPTOP_WEIGHTS = {"vexel-air": 1.2, "lumora-aero": 1.4, "nova-slate": 1.9, "vexel-strider": 2.4}


def _column(data_type: str) -> str:
    return {"numeric": "value_numeric", "boolean": "value_bool"}[data_type]


async def build_devices(session: AsyncSession) -> None:
    """Add devices to the catalog made by `build_assistant_catalog` (call it first)."""
    laptops = (
        await session.execute(select(Category).where(Category.slug == "laptops"))
    ).scalar_one()
    mobile = await add_category(session, "mobile")
    phones = await add_category(session, "smartphones", mobile)
    displays = await add_category(session, "monitors")
    weight = await add_attribute(session, laptops, "weight_kg", "numeric")
    weight.unit = "kg"
    weight.filterable = False  # as in the demo catalog: checked in code on the specs
    five_g = await add_attribute(session, phones, "has_5g", "boolean")
    inches = await add_attribute(session, displays, "screen_size_in", "numeric")
    inches.unit = "in"
    hertz = await add_attribute(session, displays, "refresh_rate_hz", "numeric")
    hertz.unit = "Hz"
    attributes = {"weight_kg": weight, "has_5g": five_g, "screen_size_in": inches,
                  "refresh_rate_hz": hertz}  # fmt: skip
    brand = Brand(slug="gadgetron", name="Gadgetron")
    session.add(brand)
    await session.flush()
    inventory = InventoryService(session)
    categories = {"smartphones": phones, "monitors": displays}
    for number, (slug, (category, price, specs)) in enumerate({**PHONES, **MONITORS}.items()):
        product = Product(
            sku=f"DEV-{number}", slug=slug, name=slug.replace("-", " ").title(),
            category_id=categories[category].id, brand_id=brand.id, status="active",
            price_cents=price, source="demo", external_id=slug, description="A device.",
            rating_count=1, rating_average=Decimal("4.0"),
            search_text=build_search_text(slug.replace("-", " "), "Gadgetron", f"DEV-{number}",
                                          None, [category]),
        )  # fmt: skip
        session.add(product)
        await session.flush()
        await _specs(session, product.id, specs, attributes)
        await inventory.set_stock(product.id, 20, 5)
    for slug, kilos in LAPTOP_WEIGHTS.items():
        product_id = (
            await session.execute(select(Product.id).where(Product.slug == slug))
        ).scalar_one()
        await _specs(session, product_id, {"weight_kg": kilos}, attributes)
    await session.commit()


async def _specs(session: AsyncSession, product_id: int, specs: dict[str, Any], attrs: Any) -> None:
    for key, value in specs.items():
        attribute = attrs[key]
        column = _column(attribute.data_type)
        converted = Decimal(str(value)) if column == "value_numeric" else value
        session.add(
            ProductSpec(product_id=product_id, attribute_id=attribute.id, **{column: converted})
        )
