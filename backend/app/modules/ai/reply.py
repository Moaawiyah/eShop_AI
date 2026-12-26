"""Builds the public reply models from live tool data (cards, comparison)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.modules.ai.refusal import REFUSAL_TEXT, RefusalReason
from app.modules.ai.schemas import (
    MAX_PRODUCTS,
    AssistantComparison,
    AssistantComparisonRow,
    AssistantProduct,
    AssistantReply,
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


def refusal_reply(conversation_id: str, reason: RefusalReason) -> AssistantReply:
    """The fixed refusal for a path that does not run the graph's guard."""
    return AssistantReply(
        conversation_id=conversation_id, mode="refusal", intent="refuse",
        message=REFUSAL_TEXT[reason], products=[], comparison=None, notice=None,
        fallback_reason=None, budget_cents=None, min_budget_cents=None, suggestions=[],
    )  # fmt: skip
