"""Search, filters, facets and sorting against PostgreSQL (SHOP-027, AC-006)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.main import create_app
from app.modules.catalog import search_queries
from app.modules.catalog.params import MAX_RESULT_WINDOW
from tests.integration.catalog_fixture import build_catalog
from tests.integration.facet_sweep import assert_facet_counts, total
from tests.integration.test_catalog_api import FORBIDDEN_KEYS, keys

pytestmark = pytest.mark.anyio
PRODUCTS, SEARCH = "/api/v1/products", "/api/v1/search"


@pytest.fixture
async def client(
    session: AsyncSession, database_settings: Settings
) -> AsyncIterator[httpx.AsyncClient]:
    await build_catalog(session)
    app = create_app(database_settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    await app.state.database.dispose()


async def slugs(client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> list[str]:
    response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    return [p["slug"] for p in response.json()["items"]]


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("strider", ["vexel-strider"]),
        ("stridr", ["vexel-strider"]),  # typo
        ("Vexl Strider", ["vexel-strider"]),  # typo in the brand
        ("arc x", ["vexel-strider"]),  # specification value
        ("SKU-3", ["vexel-buds"]),  # identifier
        ("model", []),  # draft and archived products are never found
    ],
)
async def test_keyword_search(client: httpx.AsyncClient, q: str, expected: list[str]) -> None:
    assert (await slugs(client, SEARCH, {"q": q}))[: len(expected) or None] == expected


async def test_prefix_search_and_relevance(client: httpx.AsyncClient) -> None:
    assert set(await slugs(client, SEARCH, {"q": "lum"})) == {"lumora-aero", "lumora-pods"}
    assert (await slugs(client, SEARCH, {"q": "vexel buds"}))[0] == "vexel-buds"
    ordered = await slugs(client, PRODUCTS, {"q": "lumora", "sort": "price_desc"})
    assert ordered == ["lumora-aero", "lumora-pods"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"brand": "vexel"}, {"vexel-strider", "vexel-buds"}),
        ({"brand": ["vexel", "lumora"], "price_max_cents": 7000}, {"vexel-buds", "lumora-pods"}),
        ({"price_min_cents": 7000, "price_max_cents": 90000}, {"lumora-aero", "lumora-pods"}),
        ({"availability": "out_of_stock"}, {"vexel-buds", "lumora-pods"}),  # incl. no stock row
        ({"availability": ["low_stock", "in_stock"]}, {"lumora-aero", "vexel-strider"}),
        ({"rating_min": 4}, {"vexel-strider"}),
        ({"category": "computers", "attr.ram_gb": "16"}, {"vexel-strider"}),
        ({"category": "computers", "attr.ram_gb": ["8", "16"]}, {"vexel-strider", "lumora-aero"}),
        ({"category": "laptops", "attr.screen_size_in.min": "15"}, {"vexel-strider"}),
        ({"category": "laptops", "attr.ram_gb.max": "8.0"}, {"lumora-aero"}),
        ({"category": "gaming-laptops", "attr.gpu": "Arc X"}, {"vexel-strider"}),
        ({"category": "audio", "attr.wireless": "true"}, {"vexel-buds"}),
        ({"category": "audio", "attr.wireless": "false"}, {"lumora-pods"}),
        ({"category": "gaming-laptops", "attr.gpu": "' OR '1'='1"}, set()),
    ],
)
async def test_filters(
    client: httpx.AsyncClient, params: dict[str, Any], expected: set[str]
) -> None:
    assert set(await slugs(client, PRODUCTS, params)) == expected


async def test_facets_exclude_their_own_filter(client: httpx.AsyncClient) -> None:
    body = (await client.get(PRODUCTS, params={"brand": "vexel", "category": "computers"})).json()
    facets = body["facets"]
    assert [(f["value"], f["count"]) for f in facets["brands"]] == [("lumora", 1), ("vexel", 1)]
    assert [(f["value"], f["count"]) for f in facets["categories"]] == [("laptops", 1)]
    assert [(f["value"], f["count"]) for f in facets["availability"]] == [
        ("in_stock", 1),
        ("low_stock", 0),
        ("out_of_stock", 0),
    ]
    assert [f["label"] for f in facets["rating"]] == [
        "4 stars & up",
        "3 stars & up",
        "2 stars & up",
        "1 star & up",
    ]
    ram = next(a for a in facets["attributes"] if a["key"] == "ram_gb")
    assert [(f["value"], f["label"], f["count"]) for f in ram["values"]] == [("16", "16 GB", 1)]
    assert [a["key"] for a in facets["attributes"]] == ["ram_gb"]
    priced = (await client.get(PRODUCTS, params={"price_max_cents": 6000})).json()
    assert priced["facets"]["price"] == {"min_cents": 5000, "max_cents": 150000}


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "vexel"},
        {"category": "computers"},
        {"category": "audio", "brand": "lumora"},
        {"category": "laptops", "attr.ram_gb": "16", "availability": "in_stock"},
    ],
)
async def test_every_facet_count_matches_its_selection(
    client: httpx.AsyncClient, params: dict[str, Any]
) -> None:
    assert await assert_facet_counts(client, PRODUCTS, params) > 0


@pytest.mark.parametrize(
    ("path", "params", "code"),
    [
        (SEARCH, {}, "validation_error"),
        (SEARCH, {"q": "!!! ---"}, "invalid_filter"),
        (SEARCH, {"q": "a e i o u"}, "invalid_filter"),
        (SEARCH, {"q": "x" * 101}, "validation_error"),
        (PRODUCTS, {"sort": "relevance"}, "validation_error"),
        (PRODUCTS, {"attr.ram_gb": "16"}, "invalid_filter"),
        (PRODUCTS, {"category": "audio", "attr.ram_gb": "16"}, "invalid_filter"),
        (PRODUCTS, {"category": "computers", "attr.ram_gb": "lots"}, "invalid_filter"),
        (PRODUCTS, {"category": "computers", "attr.ram_gb": "NaN"}, "invalid_filter"),
        (PRODUCTS, {"category": "audio", "attr.wireless": "yes"}, "invalid_filter"),
        (PRODUCTS, {"category": "gaming-laptops", "attr.gpu.min": "1"}, "invalid_filter"),
        (PRODUCTS, {"attr.ram_gb;drop table products": "1"}, "validation_error"),
        (PRODUCTS, {"brand": "x' OR 1=1--"}, "validation_error"),
        (PRODUCTS, {"availability": "in_stock'--"}, "validation_error"),
        (PRODUCTS, {"q": "vexel", "page": 500, "page_size": 100}, "validation_error"),
    ],
)
async def test_invalid_requests(
    client: httpx.AsyncClient, path: str, params: dict[str, Any], code: str
) -> None:
    response = await client.get(path, params=params)
    assert response.status_code == 422
    assert response.json()["code"] == code
    assert "Traceback" not in response.text
    assert await total(client, PRODUCTS, {}) == 4


async def test_injection_shaped_keywords_are_inert(client: httpx.AsyncClient) -> None:
    for q in ["'); DROP TABLE products;--", "x' OR '1'='1", "a & b | !c :* <->", "%_%"]:
        response = await client.get(SEARCH, params={"q": q})
        assert response.status_code in (200, 422), response.text
    assert await total(client, PRODUCTS, {}) == 4


async def test_search_pagination_and_no_stock_counts(client: httpx.AsyncClient) -> None:
    body = (await client.get(SEARCH, params={"q": "vexel", "page_size": 1, "page": 2})).json()
    assert body["pagination"] == {
        "page": 2,
        "page_size": 1,
        "total_items": 2,
        "total_pages": 2,
        "total_items_capped": False,
    }
    assert len(body["items"]) == 1
    assert not keys(body) & FORBIDDEN_KEYS


async def test_keyword_matches_are_capped_by_relevance(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    params = {"q": "vexel lumora"}
    matched = (await client.get(SEARCH, params=params)).json()["pagination"]["total_items"]
    assert matched >= 2
    monkeypatch.setattr(search_queries, "MAX_KEYWORD_MATCHES", matched - 1)
    body = (await client.get(SEARCH, params=params)).json()
    assert body["pagination"]["total_items"] == matched - 1
    assert body["pagination"]["total_items_capped"] is True
    assert await assert_facet_counts(client, SEARCH, {"q": "vexel lumora"}) > 0


async def test_cap_equals_result_window_and_filters_see_every_match(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert search_queries.MAX_KEYWORD_MATCHES == MAX_RESULT_WINDOW
    unfiltered = (await client.get(SEARCH, params={"q": "vexel lumora"})).json()
    assert unfiltered["pagination"]["total_items_capped"] is False
    # Exactly at the cap: nothing is dropped, so the response is not marked capped.
    monkeypatch.setattr(
        search_queries, "MAX_KEYWORD_MATCHES", unfiltered["pagination"]["total_items"]
    )
    exact = (await client.get(SEARCH, params={"q": "vexel lumora"})).json()
    assert exact["pagination"] == unfiltered["pagination"]
