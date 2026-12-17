"""Search glossary on the seeded demo catalog (SHOP-077, ADR-0023 option (a)).

Synonyms only widen the text match. Filters stay mandatory, an exact name or SKU still ranks
first, and queries without glossary words behave exactly as before (results and facets).
"""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.main import create_app
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.params import ProductListParams
from app.modules.catalog.search_glossary_data import CATEGORY_ALIASES, TERM_SYNONYMS
from app.modules.catalog.seeding import CatalogSeeder
from tests.integration.facet_sweep import assert_facet_counts

pytestmark = pytest.mark.anyio

NO_SYNONYM_QUERIES = ["gaming", "vexel", "oled tv", "ssd 1 tb", "wireless earbuds", "zzzqqq"]
LAPTOPS = {"gaming-laptops", "ultrabooks"}


@pytest.fixture(autouse=True)
async def catalog(session: AsyncSession) -> None:
    await CatalogSeeder(session).seed()


async def run(session: AsyncSession, expand: bool, **params: Any) -> Any:
    params.setdefault("page_size", 100)
    return await ProductListing(session, expand_synonyms=expand).run(
        ProductListParams.model_validate(params)
    )


def slugs(result: Any) -> list[str]:
    return [item.slug for item in result.items]


async def test_a_synonym_finds_products_the_plain_query_misses(session: AsyncSession) -> None:
    plain = await run(session, False, q="notebook")
    expanded = await run(session, True, q="notebook")
    assert plain.items == []
    assert expanded.items
    assert {i.category.slug for i in expanded.items} <= LAPTOPS


async def test_the_synonym_must_still_match_every_other_term(session: AsyncSession) -> None:
    both = set(slugs(await run(session, True, q="notebook vexel")))
    assert both
    assert both <= set(slugs(await run(session, True, q="notebook")))
    assert both <= set(slugs(await run(session, True, q="vexel")))
    assert (await run(session, True, q="notebook zzzqqq")).items == []


async def test_expansion_is_on_for_the_storefront_search_endpoint(
    session: AsyncSession, database_settings: Settings
) -> None:
    app = create_app(database_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        body = (await client.get("/api/v1/search", params={"q": "cellphone"})).json()
        assert {i["category"]["slug"] for i in body["items"]} <= {
            "flagship-phones",
            "budget-phones",
        }
        assert body["items"]
        swept = await assert_facet_counts(client, "/api/v1/search", {"q": "notebook"})
        assert swept > 0  # facet counts match the listing for a synonym query too
    await app.state.database.dispose()


NO_SYNONYM_FILTERS: list[dict[str, Any]] = [
    {},
    {"price_max_cents": 100_000},
    {"availability": ["in_stock"]},
    {"category": "audio"},
]


async def test_queries_without_glossary_words_are_identical_with_and_without_expansion(
    session: AsyncSession,
) -> None:
    for q in NO_SYNONYM_QUERIES:
        for filters in NO_SYNONYM_FILTERS:
            off = await run(session, False, q=q, **filters)
            on = await run(session, True, q=q, **filters)
            assert on.model_dump() == off.model_dump(), (q, filters)  # items, totals, facets


async def test_facets_of_a_synonym_query_describe_the_widened_result_set(
    session: AsyncSession,
) -> None:
    on = await run(session, True, q="notebook")
    assert sum(f.count for f in on.facets.brands) == on.pagination.total_items
    assert on.pagination.total_items == len(on.items)


async def test_exact_names_and_skus_keep_their_order(session: AsyncSession) -> None:
    """Matches of the shopper's own words come first, in the exact order they had before."""
    active = [p for p in load_demo_dataset().products if p.status is ProductStatus.ACTIVE]
    for product in active[::8]:
        for query in (product.name, product.sku):
            off = slugs(await run(session, False, q=query))
            on = slugs(await run(session, True, q=query))
            assert on[: len(off)] == off, query
            assert product.slug == on[0], query


async def filter_only(session: AsyncSession, **filters: Any) -> set[str]:
    found: set[str] = set()
    for page in range(1, 7):
        result = await run(session, False, page=page, **filters)
        found |= set(slugs(result))
        if page >= result.pagination.total_pages:
            break
    return found


FILTERS: list[dict[str, Any]] = [
    {"price_max_cents": 60_000},
    {"price_min_cents": 100_000, "price_max_cents": 300_000},
    {"availability": ["in_stock"]},
    {"availability": ["low_stock", "in_stock"], "rating_min": 4},
    {"brand": ["vexel", "lumora"]},
    {"category": "laptops-computers", "attr.ram_gb.min": "16"},
]


async def test_a_glossary_entry_can_never_introduce_a_product_that_fails_a_filter(
    session: AsyncSession,
) -> None:
    """Every glossary word is searched under each mandatory filter: the expanded result is
    inside the filtered set and contains the unexpanded result."""
    words = sorted({*TERM_SYNONYMS, *(w for phrase in CATEGORY_ALIASES for w in phrase.split())})
    for filters in FILTERS:
        allowed = await filter_only(session, **filters)
        assert allowed, filters
        for word in words:
            on = set(slugs(await run(session, True, q=word, **filters)))
            off = set(slugs(await run(session, False, q=word, **filters)))
            assert on <= allowed, (word, filters, sorted(on - allowed))
            assert off <= on, (word, filters)
