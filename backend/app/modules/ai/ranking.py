"""Deterministic filtering and ranking (FR-AI-003, AC-042): done in code, never by the model.

Hard filters: the budget, brand and availability (nothing out of stock is recommended) and
exclusions. Ranking: availability class, then rating, then rating count, then price (the
higher price within the budget first, or the lower price when a cheaper option is wanted),
then product ID, so the same candidates always give the same order.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from app.modules.ai.tools.schemas import ProductCard

AVAILABILITY_RANK = {"in_stock": 0, "low_stock": 1, "out_of_stock": 2}
MAX_RECOMMENDED = 4


@dataclass(frozen=True, slots=True)
class RankPrefs:
    budget_cents: int | None = None
    brands: frozenset[str] = frozenset()
    exclude_brands: frozenset[str] = frozenset()
    exclude_slugs: frozenset[str] = field(default_factory=frozenset)
    prefer_low_price: bool = False
    keep_order: bool = False  # the cards are in search order: keep it (after availability)


def eligible(cards: Iterable[ProductCard], prefs: RankPrefs) -> list[ProductCard]:
    """Candidates that satisfy every hard constraint, without duplicates."""
    seen: set[str] = set()
    kept: list[ProductCard] = []
    for card in cards:
        if card.slug in seen or card.slug in prefs.exclude_slugs:
            continue
        seen.add(card.slug)
        if card.availability == "out_of_stock":
            continue
        if prefs.budget_cents is not None and card.price_cents > prefs.budget_cents:
            continue
        if _brand_slug(card) in prefs.exclude_brands:
            continue
        if prefs.brands and _brand_slug(card) not in prefs.brands:
            continue
        kept.append(card)
    return kept


def _brand_slug(card: ProductCard) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in card.brand.lower()).split())


def _key(prefs: RankPrefs) -> Callable[[ProductCard], tuple[int, float, int, int, int]]:
    sign = 1 if prefs.prefer_low_price else -1

    def key(card: ProductCard) -> tuple[int, float, int, int, int]:
        return (
            AVAILABILITY_RANK[card.availability],
            -(card.rating_average or 0.0),
            -card.rating_count,
            sign * card.price_cents,
            card.product_id,
        )

    return key


def rank(
    cards: Sequence[ProductCard], prefs: RankPrefs, limit: int = MAX_RECOMMENDED
) -> list[ProductCard]:
    """The best `limit` eligible products in a stable order."""
    if prefs.keep_order:
        kept = eligible(cards, prefs)
        return sorted(kept, key=lambda c: AVAILABILITY_RANK[c.availability])[:limit]
    return sorted(eligible(cards, prefs), key=_key(prefs))[:limit]
