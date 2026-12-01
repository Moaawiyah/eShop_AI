"""Benchmark scenarios: add new ones (for example keyword search, SHOP-027) in `build_scenarios`."""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import count

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import params
from app.modules.catalog.models import Product
from app.modules.catalog.service import CatalogService
from perf import SOURCE
from perf.taxonomy import TAXONOMY

LISTING_TARGET_MS = 300.0  # NFR-PERF-001 (PE-1 load test; indicative here)
DETAIL_TARGET_MS = 200.0  # NFR-PERF-002
DETAIL_SAMPLE_SIZE = 50
DEEP_PAGE = 400
DEEP_PAGE_SIZE = 25

Operation = Callable[[CatalogService], Awaitable[object]]


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    operation: Operation
    target_ms: float | None = None  # p95 target when the PRD defines one


def listing(**values: object) -> Operation:
    async def run(service: CatalogService) -> object:
        return await service.list_products(params.ProductListParams.model_validate(values))

    return run


async def sample_slugs(session: AsyncSession, seed: int) -> list[str]:
    """Seeded sample of active performance product slugs."""
    query = select(Product.slug).where(Product.source == SOURCE, Product.status == "active")
    slugs = sorted((await session.scalars(query.order_by(Product.id))).all())
    return random.Random(f"{seed}:benchmark").sample(slugs, k=min(DETAIL_SAMPLE_SIZE, len(slugs)))


def build_scenarios(slugs: list[str]) -> list[Scenario]:
    top, leaf = TAXONOMY[0].slug, TAXONOMY[0].leaves[0].slug
    next_slug = count()

    async def detail(service: CatalogService) -> object:
        return await service.product(slugs[next(next_slug) % len(slugs)])

    async def tree(service: CatalogService) -> object:
        return await service.category_tree()

    async def category(service: CatalogService) -> object:
        return await service.category(leaf)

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
        Scenario("product_detail", detail, DETAIL_TARGET_MS),
        Scenario("category_tree", tree),
        Scenario("category_detail", category),
    ]
