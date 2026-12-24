"""Every storefront feature works on real products without ratings or photographs (SHOP-128)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogService
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.assistant_support import RecordingMock, ask, assistant_app, prompt_text
from tests.integration.auth_support import running_app
from tests.integration.commerce_support import customer_client, order_body, place
from tests.integration.imports_support import fetch, scalar
from tests.integration.realworld_support import (
    add_operator,
    headphones,
    load_catalog,
    monitor,
    realworld_settings,
    seed_taxonomy,
    with_photo,
)

pytestmark = pytest.mark.anyio
API = "/api/v1"


@pytest.fixture
def settings(database_settings: Settings) -> Settings:
    return realworld_settings(database_settings)


@pytest.fixture
async def catalog(
    clean_tables: Engine, live_redis: None, settings: Settings, tmp_path: Path
) -> AsyncIterator[Database]:
    database = Database(settings)
    try:
        await seed_taxonomy(database)
        add_operator(clean_tables)
        await load_catalog(
            database,
            settings,
            tmp_path,
            with_photo(headphones()),
            headphones("Strider 9", hours=45),
            monitor(),
        )
        async with database.session() as session, session.begin():
            await session.execute(text("UPDATE inventory_items SET on_hand = 50"))
        yield database
    finally:
        await database.dispose()


async def product(client: Any, words: str) -> dict[str, Any]:
    found = (await client.get(f"{API}/search", params={"q": words})).json()["items"]
    detail: dict[str, Any] = (await client.get(f"{API}/products/{found[0]['slug']}")).json()
    return detail


async def test_detail_names_the_source_of_every_fact(catalog: Database, settings: Settings) -> None:
    async with running_app(settings) as (_, client):
        detail = await product(client, "Strider 7")
        plain = await product(client, "Pane 27")
    assert detail["data_source"] == {
        "name": "Vexel specifications",
        "url": "https://maker.example.com/specs",
        "verified_on": "2026-12-22",
    }
    assert all(s["source_url"].startswith("https://") for s in detail["specifications"])
    assert detail["images"][0]["url"].startswith("/api/v1/media/products/")
    assert detail["images"][0]["source_page_url"].startswith("https://commons.")
    assert detail["mpn"] == "VX-Strider 7"
    assert (detail["reviews"], detail["rating"]) == ([], {"average": None, "count": 0})
    assert (plain["image"], plain["images"]) == (None, [])  # active without a photograph


async def test_search_filters_and_the_photograph_filter(
    catalog: Database, settings: Settings
) -> None:
    async with running_app(settings) as (_, client):

        async def names(path: str, **params: Any) -> list[str]:
            response = await client.get(f"{API}{path}", params=params)
            assert response.status_code == 200, response.text
            return sorted(item["name"] for item in response.json()["items"])

        assert await names("/search", q="vexel strider") == [
            "Vexel Strider 7 Headphones",
            "Vexel Strider 9 Headphones",
        ]
        quiet = {"category": "over-ear-headphones", "attr.noise_cancelling": "true"}
        assert len(await names("/products", **quiet)) == 2
        assert await names("/products", category="monitors", brand="arcwave") == [
            "Arcwave Pane 27 Monitor"
        ]
        assert await names("/products", has_photo="true") == ["Vexel Strider 7 Headphones"]
        assert len(await names("/products", has_photo="false")) == 2


async def test_ratings_cannot_be_filtered_sorted_or_seen(
    catalog: Database, settings: Settings
) -> None:
    async with running_app(settings) as (_, client):
        for params in ({"rating_min": 4}, {"sort": "rating"}):
            response = await client.get(f"{API}/products", params=params)
            assert (response.status_code, response.json()["code"]) == (422, "invalid_filter")
        listing = (await client.get(f"{API}/products")).json()
    assert listing["facets"]["rating"] == []
    assert {i["rating"]["count"] for i in listing["items"]} == {0}


async def test_comparison_leaves_missing_facts_empty(catalog: Database, settings: Settings) -> None:
    async with running_app(settings) as (_, client):
        slugs = [(await product(client, q))["slug"] for q in ("Strider 7", "Strider 9", "Pane 27")]
    async with catalog.session() as session:
        result = await CatalogService(session).compare(slugs)
    battery = next(row for row in result.rows if row.key == "battery_hours")
    assert [cell.display if cell else None for cell in battery.cells] == ["30 h", "45 h", None]
    assert battery.differs


async def test_cart_and_simulated_checkout(
    catalog: Database, settings: Settings, migrated: Engine
) -> None:
    async with customer_client(settings) as (_, client):
        detail = await product(client, "Pane 27")
        path = f"{API}/cart/items/{detail['product_id']}"
        cart = (await client.put(path, json={"quantity": 2})).json()
        assert cart["lines"][0]["product"]["image"] is None
        total = cart["shipping_options"][0]["total_cents"]
        method = cart["shipping_options"][0]["method"]
        order = await place(client, order_body(total, shipping_method=method))
        assert order.status_code == 201, order.text
        assert order.json()["items"][0]["product_name"] == "Arcwave Pane 27 Monitor"
    assert scalar(migrated, "SELECT min(on_hand) FROM inventory_items") == 48


async def test_the_assistant_recommends_only_imported_products(
    catalog: Database, settings: Settings
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, provider):
        await client.get(f"{API}/auth/csrf")
        reply = (await ask(client, "Recommend noise cancelling headphones")).json()
        names = {p["name"] for p in reply["products"]}
        assert names == {"Vexel Strider 7 Headphones", "Vexel Strider 9 Headphones"}
        assert all(p["rating_count"] == 0 for p in reply["products"])
        assert "rating" not in reply["message"].lower()
        nothing = (await ask(client, "Recommend an AeroPhone 99 Ultra from Zentrix")).json()
        assert {p["name"] for p in nothing["products"]} <= names | {"Arcwave Pane 27 Monitor"}
        assert "maker.example.com" not in prompt_text(provider.requests)  # type: ignore[attr-defined]


async def test_facts_are_read_only_in_the_back_office(
    catalog: Database, settings: Settings, migrated: Engine
) -> None:
    ((product_id, version),) = fetch(
        migrated, "SELECT id, updated_at FROM products WHERE name LIKE '%Pane 27%'"
    )
    async with signed_in(settings, migrated) as (_, client, _user):
        path = f"{ADMIN}/products/{product_id}"
        body = {"updated_at": version.isoformat()}
        renamed = await client.patch(path, json={**body, "name": "Something else"})
        assert renamed.status_code == 409, renamed.text
        assert renamed.json()["code"] == "verified_facts_read_only"
        for fact in ({"brand": "Other"}, {"description": "Invented."}, {"images": []}):
            unchanged = fact == {"images": []}  # the product has no photograph to remove
            assert (await client.patch(path, json={**body, **fact})).status_code == (
                200 if unchanged else 409
            )
        specs = await client.patch(path, json={**body, "specifications": {"screen_size_in": 32}})
        assert specs.status_code == 409
        category = (await client.get(f"{ADMIN}/categories")).json()["items"][0]
        rename = {"name": "Other", "updated_at": category["updated_at"]}
        renamed = await client.patch(f"{ADMIN}/categories/{category['id']}", json=rename)
        assert (renamed.status_code, renamed.json()["code"]) == (409, "verified_facts_read_only")
        units = {"attributes": [], "updated_at": category["updated_at"]}
        path_units = f"{ADMIN}/categories/{category['id']}/attributes"
        assert (await client.put(path_units, json=units)).status_code == 409
        upload = await client.post(
            f"{ADMIN}/imports/dry-runs",
            params={"filename": "facts.json", "source": "realworld"},
            content=b'{"products": []}',
            headers={"Content-Type": "application/json"},
        )
        assert (upload.status_code, upload.json()["code"]) == (409, "verified_facts_read_only")
        priced = await client.patch(path, json={**body, "price_cents": 12_399})
        assert priced.status_code == 200, priced.text
    assert scalar(migrated, "SELECT count(*) FROM categories WHERE name = 'Other'") == 0
    rows = fetch(migrated, "SELECT name, price_cents FROM products WHERE id = :id", id=product_id)
    assert rows == [("Arcwave Pane 27 Monitor", 12_399)]
