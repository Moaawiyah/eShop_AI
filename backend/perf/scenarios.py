"""Benchmark scenarios (add new ones in `build_scenarios`).

Listings and searches go through `ProductListing` (filters, facets and keyword
matching, SHOP-027); details, the tree and categories through `CatalogService`.
"""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import count

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import params
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.models import Product
from app.modules.catalog.service import CatalogService
from perf import SOURCE
from perf.taxonomy import TAXONOMY

LISTING_TARGET_MS = 300.0  # NFR-PERF-001 (PE-1 load test; indicative here)
DETAIL_TARGET_MS = 200.0  # NFR-PERF-002
DETAIL_SAMPLE_SIZE = 50
DEEP_PAGE = 400
DEEP_PAGE_SIZE = 25

Operation = Callable[[AsyncSession], Awaitable[object]]


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    operation: Operation
    target_ms: float | None = None  # p95 target when the PRD defines one


def listing(**values: object) -> Operation:
    async def run(session: AsyncSession) -> object:
        return await ProductListing(session).run(params.ProductListParams.model_validate(values))

    return run


async def sample_slugs(session: AsyncSession, seed: int) -> list[str]:
    """Seeded sample of active performance product slugs."""
    query = select(Product.slug).where(Product.source == SOURCE, Product.status == "active")
    slugs = sorted((await session.scalars(query.order_by(Product.id))).all())
    return random.Random(f"{seed}:benchmark").sample(slugs, k=min(DETAIL_SAMPLE_SIZE, len(slugs)))


def build_scenarios(slugs: list[str]) -> list[Scenario]:
    top, leaf = TAXONOMY[0].slug, TAXONOMY[0].leaves[0].slug
    next_slug = count()

    async def detail(session: AsyncSession) -> object:
        return await CatalogService(session).product(slugs[next(next_slug) % len(slugs)])

    async def tree(session: AsyncSession) -> object:
        return await CatalogService(session).category_tree()

    async def category(session: AsyncSession) -> object:
        return await CatalogService(session).category(leaf)

    return [
        Scenario("listing_newest_page1", listing(), LISTING_TARGET_MS),
        Scenario("listing_top_category", listing(category=top), LISTING_TARGET_MS),
        Scenario(
            "listing_leaf_price_asc", listing(category=leaf, sort="price_asc"), LISTING_TARGET_MS
        ),
        Scenario("listing_rating", listing(sort="rating"), LISTING_TARGET_MS),
        Scenario(
            "listing_deep_page",
            listing(page=DEEP_PAGE, page_size=DEEP_PAGE_SIZE),
            LISTING_TARGET_MS,
        ),
        Scenario(
            "listing_leaf_three_filters",
            listing(
                category=leaf,
                availability=["in_stock"],
                price_max_cents=150_000,
                sort="price_asc",
                **{"attr.storage_type": "SSD", "attr.screen_size_in.min": "14"},
            ),
            LISTING_TARGET_MS,
        ),
        Scenario("search_keyword", listing(q="laptop"), LISTING_TARGET_MS),
        Scenario("search_typo", listing(q="lapotp orbt"), LISTING_TARGET_MS),
        Scenario("search_common_terms", listing(q="16 gb tablet"), LISTING_TARGET_MS),
        Scenario(
            "search_with_filters",
            listing(q="orbit", category=top, availability=["in_stock"], sort="price_desc"),
            LISTING_TARGET_MS,
        ),
        Scenario("product_detail", detail, DETAIL_TARGET_MS),
        Scenario("category_tree", tree),
        Scenario("category_detail", category),
    ]
