"""Catalog read API against real PostgreSQL (SHOP-026, AC-029)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.main import create_app
from tests.integration.catalog_fixture import build_catalog

pytestmark = pytest.mark.anyio
FORBIDDEN_KEYS = {"on_hand", "low_stock_threshold", "stock", "quantity", "inventory", "id"}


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


def keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


async def test_category_tree(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/categories")).json()
    assert [c["slug"] for c in body["items"]] == ["audio", "computers"]
    computers = body["items"][1]
    assert computers["children"][0]["slug"] == "laptops"
    assert computers["children"][0]["children"][0]["slug"] == "gaming-laptops"


async def test_category_detail_inherits_attributes(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/categories/gaming-laptops")).json()
    assert [c["slug"] for c in body["path"]] == ["computers", "laptops", "gaming-laptops"]
    assert [a["key"] for a in body["attributes"]] == ["ram_gb", "screen_size_in", "gpu"]
    assert body["children"] == []


async def test_list_shows_only_active_products_newest_first(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/products")).json()
    assert [p["slug"] for p in body["items"]] == [
        "lumora-aero",
        "vexel-strider",
        "vexel-buds",
        "lumora-pods",
    ]
    assert body["pagination"] == {
        "page": 1,
        "page_size": 24,
        "total_items": 4,
        "total_pages": 1,
        "total_items_capped": False,
    }
    by_slug = {p["slug"]: p for p in body["items"]}
    assert by_slug["vexel-strider"]["availability"] == "in_stock"
    assert by_slug["lumora-aero"]["availability"] == "low_stock"
    assert by_slug["vexel-buds"]["availability"] == "out_of_stock"
    assert by_slug["lumora-pods"]["availability"] == "out_of_stock"  # no stock row
    assert by_slug["vexel-strider"]["rating"] == {"average": 4.0, "count": 2}
    assert by_slug["vexel-strider"]["image"]["url"] == "/demo/vexel-strider.svg"


async def test_pagination_and_category_subtree(client: httpx.AsyncClient) -> None:
    second = (await client.get("/api/v1/products", params={"page": 2, "page_size": 3})).json()
    assert [p["slug"] for p in second["items"]] == ["lumora-pods"]
    assert second["pagination"]["total_pages"] == 2
    computers = (await client.get("/api/v1/products", params={"category": "computers"})).json()
    assert {p["slug"] for p in computers["items"]} == {"lumora-aero", "vexel-strider"}


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("price_asc", ["vexel-buds", "lumora-pods", "lumora-aero", "vexel-strider"]),
        ("price_desc", ["vexel-strider", "lumora-aero", "lumora-pods", "vexel-buds"]),
        ("rating", ["vexel-strider", "vexel-buds", "lumora-aero", "lumora-pods"]),
    ],
)
async def test_sorting(client: httpx.AsyncClient, sort: str, expected: list[str]) -> None:
    body = (await client.get("/api/v1/products", params={"sort": sort})).json()
    assert [p["slug"] for p in body["items"]] == expected


async def test_product_detail(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/products/vexel-strider")).json()
    assert body["sku"] == "SKU-1"
    assert body["price_cents"] == 150000
    assert body["list_price_cents"] == 160000
    assert [c["slug"] for c in body["category_path"]] == ["computers", "laptops", "gaming-laptops"]
    specs = {s["key"]: s for s in body["specifications"]}
    assert [s["key"] for s in body["specifications"]] == ["ram_gb", "screen_size_in", "gpu"]
    assert (specs["ram_gb"]["value"], specs["ram_gb"]["display"]) == (16, "16 GB")
    assert specs["screen_size_in"]["display"] == "15.6 in"
    assert specs["gpu"]["value"] == "Arc X"
    assert [r["rating"] for r in body["reviews"]] == [3, 5]  # newest first
    assert all(r["is_demo"] for r in body["reviews"])
    buds = (await client.get("/api/v1/products/vexel-buds")).json()
    assert buds["specifications"][0]["value"] is True


@pytest.mark.parametrize("slug", ["old-model", "draft-model", "missing"])
async def test_non_public_products_are_not_found(client: httpx.AsyncClient, slug: str) -> None:
    response = await client.get(f"/api/v1/products/{slug}")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "product_not_found"


@pytest.mark.parametrize(
    ("path", "params", "status", "code"),
    [
        ("/api/v1/categories/missing", {}, 404, "category_not_found"),
        ("/api/v1/products", {"category": "missing"}, 404, "category_not_found"),
        ("/api/v1/products", {"unknown": "1"}, 422, "validation_error"),
        ("/api/v1/products", {"page": 0}, 422, "validation_error"),
        ("/api/v1/products", {"page_size": 101}, 422, "validation_error"),
        ("/api/v1/products", {"page": 101, "page_size": 100}, 422, "validation_error"),
        ("/api/v1/products", {"sort": "relevance"}, 422, "validation_error"),
        ("/api/v1/products", {"sort": "price_cents; DROP TABLE products"}, 422, "validation_error"),
        ("/api/v1/products", {"category": "x' OR '1'='1"}, 422, "validation_error"),
        ("/api/v1/products/x' OR '1'='1", {}, 422, "validation_error"),
        ("/api/v1/categories/BAD", {}, 422, "validation_error"),
    ],
)
async def test_invalid_requests_return_problems(
    client: httpx.AsyncClient, path: str, params: dict[str, Any], status: int, code: str
) -> None:
    response = await client.get(path, params=params)
    assert response.status_code == status
    body = response.json()
    assert body["code"] == code
    assert "Traceback" not in response.text
    assert (await client.get("/api/v1/products")).json()["pagination"]["total_items"] == 4


async def test_no_response_contains_stock_counts(client: httpx.AsyncClient) -> None:
    """AC-029 contract: customer-facing responses expose availability categories only."""
    paths = ["/api/v1/categories", "/api/v1/categories/laptops", "/api/v1/products"]
    paths += [f"/api/v1/products/{slug}" for slug in ("vexel-strider", "lumora-aero", "vexel-buds")]
    for path in paths:
        body = (await client.get(path)).json()
        assert not keys(body) & FORBIDDEN_KEYS, path
