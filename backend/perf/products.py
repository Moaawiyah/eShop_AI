"""Deterministic product generation: every value derives from the seed and a fixed base date."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.modules.catalog.domain import build_search_text, format_spec_value
from perf import SOURCE
from perf.names import (
    REVIEW_BODIES,
    REVIEW_TITLES,
    SENTENCES,
    SERIES,
    make_brands,
    person_name,
    review_tier,
)
from perf.taxonomy import LEAVES, AttributeDef, LeafDef, TopDef

Record = dict[str, Any]

BASE_DATE = datetime(2026, 12, 1, tzinfo=UTC)
BRAND_COUNT = 60
MINUTES_PER_YEAR = 365 * 24 * 60
LEAF_WEIGHTS = tuple(len(top.leaves) for top, _ in LEAVES)


def iso(moment: datetime) -> str:
    return moment.isoformat()


def kebab(text: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def pick_status(rng: random.Random) -> str:
    """About 97% active, 1% draft, 2% archived."""
    roll = rng.randrange(100)
    return "active" if roll < 97 else "draft" if roll == 97 else "archived"


def pick_stock(rng: random.Random) -> dict[str, int]:
    """About 10% out of stock, 15% low stock, 75% in stock."""
    threshold = rng.choice((3, 5, 10))
    roll = rng.randrange(100)
    if roll < 10:
        on_hand = 0
    elif roll < 25:
        on_hand = rng.randint(1, threshold)
    else:
        on_hand = rng.randint(threshold + 1, 500)
    return {"on_hand": on_hand, "low_stock_threshold": threshold}


def rating_average(ratings: list[int]) -> str | None:
    if not ratings:
        return None
    mean = Decimal(sum(ratings)) / len(ratings)
    return str(mean.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def make_reviews(rng: random.Random, number: int, name: str, created: datetime) -> list[Record]:
    reviews: list[Record] = []
    for k in range(rng.choices(range(6), weights=(30, 20, 20, 15, 10, 5))[0]):
        rating = rng.choices(range(1, 6), weights=(5, 7, 15, 35, 38))[0]
        tier = review_tier(rating)
        moment = created + timedelta(minutes=rng.randrange(MINUTES_PER_YEAR // 4))
        reviews.append(
            {
                "external_id": f"perf-r{number:06d}-{k + 1}",
                "author_display_name": person_name(rng),
                "rating": rating,
                "title": rng.choice(REVIEW_TITLES[tier]),
                "body": f"{rng.choice(REVIEW_BODIES[tier])} ({name})",
                "created_at": iso(min(moment, BASE_DATE)),
            }
        )
    return reviews


def make_specs(rng: random.Random, definitions: tuple[AttributeDef, ...]) -> list[Record]:
    specs: list[Record] = []
    for definition in definitions:
        value = definition.convert(rng.choice(definition.choices))
        specs.append(
            {
                "key": definition.key,
                "value": value if isinstance(value, bool | str) else str(value),
                "text": format_spec_value(value, definition.unit),
            }
        )
    return specs


def make_product(
    rng: random.Random, number: int, top: TopDef, leaf: LeafDef, brands: list[str]
) -> Record:
    brand = rng.choice(brands)
    name = f"{brand} {rng.choice(SERIES)} {rng.randint(100, 999)} {leaf.noun}"
    sku = f"PERF-{number:06d}"
    mpn = f"{brand[:3].upper()}-{number:06d}"
    low, high = leaf.price_dollars
    price = rng.randint(low, high) * 100 + 99
    list_price = (
        price + price * rng.choice((5, 10, 15, 20, 25)) // 100 if rng.random() < 0.25 else None
    )
    created = BASE_DATE - timedelta(minutes=rng.randrange(1, MINUTES_PER_YEAR))
    specs = make_specs(rng, (*top.attributes, *leaf.attributes))
    reviews = make_reviews(rng, number, name, created)
    ratings = [r["rating"] for r in reviews]
    key_specs = [s["text"] for s in specs if not isinstance(s["value"], bool)]
    return {
        "external_id": f"perf-{number:06d}",
        "sku": sku,
        "slug": f"{kebab(name)}-{number:06d}",
        "name": name,
        "description": f"{name} is a synthetic {leaf.noun.lower()}. {rng.choice(SENTENCES)}",
        "mpn": mpn,
        "gtin": f"2{number:012d}",
        "brand": brand,
        "category_slug": leaf.slug,
        "price_cents": price,
        "list_price_cents": list_price,
        "status": pick_status(rng),
        "created_at": iso(created),
        "rating_average": rating_average(ratings),
        "rating_count": len(ratings),
        "search_text": build_search_text(name, brand, sku, mpn, key_specs),
        "stock": pick_stock(rng),
        "specs": specs,
        "reviews": reviews,
        "source": SOURCE,
    }


def generate_products(seed: int, count: int) -> tuple[list[str], list[Record]]:
    """Brand names and `count` products; the first products visit every leaf category."""
    rng = random.Random(f"{seed}:products")
    brands = make_brands(rng, BRAND_COUNT)
    products: list[Record] = []
    for number in range(1, count + 1):
        if number <= len(LEAVES):
            top, leaf = LEAVES[number - 1]
        else:
            top, leaf = rng.choices(LEAVES, weights=LEAF_WEIGHTS)[0]
        products.append(make_product(rng, number, top, leaf, brands))
    return brands, products
