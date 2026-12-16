"""Builds the public reply models from live tool data (cards, comparison)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.modules.ai.schemas import (
    MAX_PRODUCTS,
    AssistantComparison,
    AssistantComparisonRow,
    AssistantProduct,
)
from app.modules.ai.tools.schemas import CompareProductsOutput, ProductCard


def product_view(card: ProductCard, reason: str | None = None) -> AssistantProduct:
    """Every field except `reason` is copied from the live catalog card."""
    return AssistantProduct(
        product_id=card.product_id,
        slug=card.slug,
        name=card.name,
        brand=card.brand,
        category_slug=card.category_slug,
        price_cents=card.price_cents,
        list_price_cents=card.list_price_cents,
        availability=card.availability,
        image_url=card.image_url,
        rating_average=card.rating_average,
        rating_count=card.rating_count,
        reason=reason,
    )


def product_views(
    cards: Sequence[ProductCard], reasons: Mapping[str, str] | None = None
) -> list[AssistantProduct]:
    return [product_view(c, (reasons or {}).get(c.slug)) for c in cards[:MAX_PRODUCTS]]


def comparison_view(result: CompareProductsOutput) -> AssistantComparison:
    return AssistantComparison(
        slugs=[p.slug for p in result.products],
        rows=[
            AssistantComparisonRow(
                key=row.key,
                name=row.name,
                unit=row.unit,
                cells=[cell.display if cell else None for cell in row.cells],
                differs=row.differs,
            )
            for row in result.rows
        ],
    )
