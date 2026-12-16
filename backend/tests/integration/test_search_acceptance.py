"""Search acceptance on the seeded demo catalog (AC-006, AC-007)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx2 as httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.main import create_app
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.seeding import CatalogSeeder
from tests.integration.facet_sweep import assert_facet_counts

pytestmark = pytest.mark.anyio


@pytest.fixture
async def client(
    session: AsyncSession, database_settings: Settings
) -> AsyncIterator[httpx.AsyncClient]:
    await CatalogSeeder(session).seed()
    app = create_app(database_settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    await app.state.database.dispose()


def single_typos(name: str) -> list[str]:
    """Drop, swap and replace one character in the longest alphabetic word."""
    words = name.split()
    index = max(range(len(words)), key=lambda i: (len(words[i]) * words[i].isalpha(), -i))
    word, mid = words[index], len(words[index]) // 2
    replacement = "z" if word[mid] == "x" else "x"
    variants = [
        word[:mid] + word[mid + 1 :],
        word[: mid - 1] + word[mid] + word[mid - 1] + word[mid + 1 :],
        word[:mid] + replacement + word[mid + 1 :],
    ]
    return [" ".join([*words[:index], v, *words[index + 1 :]]) for v in variants]


async def test_single_typo_in_a_product_name_finds_it_in_the_top_five(
    client: httpx.AsyncClient,
) -> None:
    """AC-007 for every active demo product and three kinds of typo."""
    checked = 0
    active = [p for p in load_demo_dataset().products if p.status is ProductStatus.ACTIVE]
    for product in active:
        for query in single_typos(product.name):
            body = (await client.get("/api/v1/search", params={"q": query})).json()
            top = [item["slug"] for item in body["items"][:5]]
            assert product.slug in top, (query, top)
            checked += 1
    assert checked == len(active) * 3


async def test_facet_counts_match_results_in_every_top_level_category(
    client: httpx.AsyncClient,
) -> None:
    """AC-006 across the demo catalog, including attribute facets."""
    tree = (await client.get("/api/v1/categories")).json()["items"]
    assert len(tree) == 8
    checked = await assert_facet_counts(client, "/api/v1/products", {})
    for category in tree:
        checked += await assert_facet_counts(
            client, "/api/v1/products", {"category": category["slug"]}
        )
    checked += await assert_facet_counts(client, "/api/v1/search", {"q": "gaming"})
    assert checked > 200
