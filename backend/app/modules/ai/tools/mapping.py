"""Catalog public models to tool output models: sanitizing, length capping, public fields only."""

from __future__ import annotations

from app.integrations.mcp import sanitize_text
from app.modules.ai.tools.schemas import (
    DESCRIPTION_CAP,
    NAME_CAP,
    TEXT_CAP,
    CompareCell,
    CompareRow,
    ProductCard,
    SpecificationOut,
)
from app.modules.catalog.comparison import ComparisonRow
from app.modules.catalog.schemas import ProductSummary, Specification


def clean(value: str, cap: int = NAME_CAP) -> str:
    return sanitize_text(value, cap)


def card(product: ProductSummary) -> ProductCard:
    return ProductCard(
        product_id=product.product_id,
        slug=product.slug,
        name=clean(product.name),
        brand=clean(product.brand.name),
        category_slug=product.category.slug,
        category_name=clean(product.category.name),
        price_cents=product.price_cents,
        list_price_cents=product.list_price_cents,
        availability=product.availability,
        rating_average=product.rating.average,
        rating_count=product.rating.count,
        image_url=product.image.url if product.image else None,
    )


def _value(spec: Specification) -> bool | float | str:
    return clean(spec.value, TEXT_CAP) if isinstance(spec.value, str) else spec.value


def specification(spec: Specification) -> SpecificationOut:
    return SpecificationOut(
        key=spec.key,
        name=clean(spec.name),
        value=_value(spec),
        unit=clean(spec.unit, 20) if spec.unit else None,
        display=clean(spec.display, TEXT_CAP),
    )


def comparison_row(row: ComparisonRow) -> CompareRow:
    return CompareRow(
        key=row.key,
        name=clean(row.name),
        unit=clean(row.unit, 20) if row.unit else None,
        cells=[
            CompareCell(value=_value(c), display=clean(c.display, TEXT_CAP)) if c else None
            for c in row.cells
        ],
        differs=row.differs,
    )


def description(text: str) -> str:
    return clean(text, DESCRIPTION_CAP)
