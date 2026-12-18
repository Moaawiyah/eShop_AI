"""The seeded request pool of the PE-1 load test (SHOP-081, PRD 14.1).

`build_workload` is pure: the same seed, dataset and id map give the same JSON. The k6 scripts
read this file and draw from it with their own seeded generator, so a run is reproducible.
Query strings only use filters that exist in the category schema, so every listing is a 200.
"""

from __future__ import annotations

import random
from typing import Any
from urllib.parse import urlencode

from perf.dataset import Dataset
from perf.products import Record
from perf.taxonomy import LEAVES, AttributeDef

WORKLOAD_VERSION = "perf-workload-v1"
LISTING_QUERIES = 300
SEARCH_QUERIES = 300
COMPARE_GROUPS = 100
PRODUCT_POOL = 2_000
SORTS = ("newest", "price_asc", "price_desc", "rating")
SEARCH_SORTS = ("relevance", "price_asc", "price_desc", "rating")


def attribute_filter(rng: random.Random, definition: AttributeDef) -> tuple[str, str]:
    value = str(rng.choice(definition.choices))
    if definition.data_type.value == "numeric":
        return f"attr.{definition.key}.min", value
    return f"attr.{definition.key}", value.lower() if value in ("True", "False") else value


def facet_filters(
    rng: random.Random, leaf_attributes: tuple[AttributeDef, ...], brands: list[str]
) -> list[tuple[str, str]]:
    """One to three filters: attributes of the category, price, availability, brand, rating."""
    pool: list[tuple[str, str]] = [attribute_filter(rng, d) for d in leaf_attributes]
    pool += [
        ("price_max_cents", str(rng.choice((50_000, 100_000, 150_000, 250_000)))),
        ("availability", "in_stock"),
        ("brand", rng.choice(brands).lower()),
        ("rating_min", str(rng.randint(2, 4))),
    ]
    rng.shuffle(pool)
    chosen: dict[str, str] = {}
    for name, value in pool[: rng.randint(1, 3)]:
        chosen.setdefault(name, value)
    return list(chosen.items())


def listing_queries(seed: int, brands: list[str]) -> list[str]:
    rng = random.Random(f"{seed}:workload:listing")
    queries = []
    for _ in range(LISTING_QUERIES):
        top, leaf = rng.choice(LEAVES)
        params = [
            ("category", leaf.slug),
            *facet_filters(rng, (*top.attributes, *leaf.attributes), brands),
        ]
        params += [("sort", rng.choice(SORTS)), ("page", str(rng.randint(1, 3)))]
        queries.append(urlencode(params))
    return queries


def search_queries(seed: int, dataset: Dataset) -> list[str]:
    rng = random.Random(f"{seed}:workload:search")
    nouns = sorted({leaf.noun.lower() for _, leaf in LEAVES})
    series = [
        s.lower() for s in ("Nova", "Apex", "Pulse", "Echo", "Vista", "Orbit", "Flux", "Prime")
    ]
    brands = [b.lower() for b in dataset.brands]
    queries = []
    for _ in range(SEARCH_QUERIES):
        words = rng.choice(
            [
                [rng.choice(brands), rng.choice(nouns)],
                [rng.choice(series), rng.choice(nouns)],
                [rng.choice(nouns)],
                [rng.choice(brands), rng.choice(series)],
            ]
        )
        params = [("q", " ".join(words)), ("sort", rng.choice(SEARCH_SORTS))]
        if rng.random() < 0.3:
            params.append(("availability", "in_stock"))
        queries.append(urlencode(params))
    return queries


def purchasable(product: Record) -> bool:
    stock = product["stock"]
    return bool(product["status"] == "active" and stock["on_hand"] > stock["low_stock_threshold"])


def product_pool(seed: int, dataset: Dataset, ids: dict[str, int]) -> list[dict[str, Any]]:
    """Active products in stock (so cart and checkout succeed), with their database ids."""
    rng = random.Random(f"{seed}:workload:products")
    candidates = [p for p in dataset.products if purchasable(p) and p["external_id"] in ids]
    sample = rng.sample(candidates, k=min(PRODUCT_POOL, len(candidates)))
    return [
        {"id": ids[p["external_id"]], "slug": p["slug"], "price_cents": p["price_cents"]}
        for p in sample
    ]


def compare_groups(seed: int, dataset: Dataset) -> list[list[str]]:
    """Two to four active products of one leaf category (the comparison page loads each)."""
    rng = random.Random(f"{seed}:workload:compare")
    by_leaf: dict[str, list[str]] = {}
    for product in dataset.products:
        if product["status"] == "active":
            by_leaf.setdefault(product["category_slug"], []).append(product["slug"])
    leaves = sorted(slug for slug, slugs in by_leaf.items() if len(slugs) >= 4)
    return [
        rng.sample(by_leaf[leaf], k=rng.randint(2, 4))
        for leaf in (rng.choice(leaves) for _ in range(COMPARE_GROUPS))
    ]


def build_workload(seed: int, dataset: Dataset, ids: dict[str, int]) -> dict[str, Any]:
    return {
        "version": WORKLOAD_VERSION,
        "seed": seed,
        "listings": listing_queries(seed, dataset.brands),
        "searches": search_queries(seed, dataset),
        "products": product_pool(seed, dataset, ids),
        "compare_groups": compare_groups(seed, dataset),
    }
