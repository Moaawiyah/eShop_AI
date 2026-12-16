"""Deterministic filtering and ranking: budget invariants and stable order (AC-042)."""

from __future__ import annotations

import random

import pytest

from app.modules.ai.ranking import MAX_RECOMMENDED, RankPrefs, eligible, rank
from app.modules.ai.tools.schemas import ProductCard


def card(
    number: int,
    price: int,
    *,
    rating: float | None = 4.0,
    count: int = 3,
    availability: str = "in_stock",
    brand: str = "Vexel",
) -> ProductCard:
    return ProductCard(
        product_id=number,
        slug=f"p-{number}",
        name=f"Product {number}",
        brand=brand,
        category_slug="laptops",
        category_name="Laptops",
        price_cents=price,
        list_price_cents=None,
        availability=availability,  # type: ignore[arg-type]
        rating_average=rating,
        rating_count=count,
        image_url=None,
    )


def test_the_budget_is_a_hard_filter_inclusive_at_the_limit() -> None:
    cards = [card(1, 99_999), card(2, 100_000), card(3, 100_001)]
    kept = [c.slug for c in rank(cards, RankPrefs(budget_cents=100_000))]
    assert sorted(kept) == ["p-1", "p-2"]


def test_random_catalogs_never_exceed_the_budget() -> None:
    rng = random.Random(20261216)  # noqa: S311 - a fixed seed for reproducible data
    for _ in range(200):
        cards = [
            card(i, rng.randint(1, 500_000), rating=rng.choice([None, 3.5, 4.5])) for i in range(30)
        ]
        budget = rng.randint(1, 500_000)
        result = rank(cards, RankPrefs(budget_cents=budget), limit=10)
        assert all(c.price_cents <= budget for c in result)
        assert len(result) <= 10


def test_out_of_stock_products_are_never_recommended() -> None:
    cards = [card(1, 100, availability="out_of_stock"), card(2, 200, availability="low_stock")]
    assert [c.slug for c in rank(cards, RankPrefs())] == ["p-2"]


def test_in_stock_ranks_before_low_stock_then_rating_then_count() -> None:
    cards = [
        card(1, 100, availability="low_stock", rating=5.0),
        card(2, 100, rating=3.0),
        card(3, 100, rating=4.5, count=2),
        card(4, 100, rating=4.5, count=9),
    ]
    assert [c.slug for c in rank(cards, RankPrefs())] == ["p-4", "p-3", "p-2", "p-1"]


def test_ties_break_by_price_then_product_id_independent_of_input_order() -> None:
    cards = [card(5, 300), card(3, 300), card(4, 400), card(2, 200)]
    expected = ["p-4", "p-3", "p-5", "p-2"]  # same rating: higher price first, then id
    assert [c.slug for c in rank(cards, RankPrefs())] == expected
    assert [c.slug for c in rank(list(reversed(cards)), RankPrefs())] == expected
    cheap = [c.slug for c in rank(cards, RankPrefs(prefer_low_price=True))]
    assert cheap == ["p-2", "p-3", "p-5", "p-4"]


def test_brands_exclusions_and_duplicates_are_applied_and_the_list_is_capped() -> None:
    cards = [card(1, 100, brand="Lumora Labs"), card(2, 100), card(2, 100)]
    assert [c.slug for c in eligible(cards, RankPrefs(brands=frozenset({"lumora-labs"})))] == [
        "p-1"
    ]
    assert [c.slug for c in eligible(cards, RankPrefs(exclude_slugs=frozenset({"p-1"})))] == ["p-2"]
    many = [card(i, 100 + i) for i in range(20)]
    assert len(rank(many, RankPrefs())) == MAX_RECOMMENDED


@pytest.mark.parametrize("limit", [1, 3])
def test_limit_is_honoured(limit: int) -> None:
    assert len(rank([card(i, 100) for i in range(8)], RankPrefs(), limit)) == limit
