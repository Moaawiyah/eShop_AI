"""Price history API: authorization, filters and fields (SHOP-056, FR-IMP-010, AC-025)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import running_app
from tests.integration.catalog_factories import add_category, add_product

pytestmark = pytest.mark.anyio
URL = f"{ADMIN}/price-history"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def seed(settings: Settings, engine: Engine) -> tuple[int, int]:
    database = Database(settings)
    try:
        async with database.session() as session:
            category = await add_category(session, "laptops")
            one = await add_product(session, category, sku="A-1", slug="a-1", name="Alpha <b>")
            two = await add_product(session, category, sku="B-1", slug="b-1", name="Beta")
            await session.commit()
            ids = (one.id, two.id)
    finally:
        await database.dispose()
    sql = (
        "INSERT INTO price_history (product_id, old_price_cents, new_price_cents, source,"
        " simulated, changed_at) VALUES (:p, :o, :n, :s, :sim, :at)"
    )
    with engine.begin() as conn:
        for p, o, n, s, sim, at in (
            (ids[0], 1000, 1200, "file-import", False, "2026-12-01T10:00:00Z"),
            (ids[0], 1200, 900, "price-simulator", True, "2026-12-10T10:00:00Z"),
            (ids[1], 500, 550, "file-import", False, "2026-12-05T10:00:00Z"),
        ):
            conn.execute(text(sql), {"p": p, "o": o, "n": n, "s": s, "sim": sim, "at": at})
    return ids


@pytest.mark.parametrize("role", [None, "order_manager", "devops_operator"])
async def test_roles_without_import_read_get_403(
    role: str | None, database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, "other@example.com", role=role) as (
        _,
        client,
        _user,
    ):
        assert (await client.get(URL)).status_code == 403


async def test_anonymous_callers_get_401(database_settings: Settings, clean_tables: Engine) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await client.get(URL)).status_code == 401


@pytest.mark.parametrize("role", ["catalog_manager", "administrator"])
async def test_catalog_managers_and_administrators_see_the_history_newest_first(
    role: str, database_settings: Settings, clean_tables: Engine
) -> None:
    ids = await seed(database_settings, clean_tables)
    async with signed_in(database_settings, clean_tables, role=role) as (_, client, _user):
        response = await client.get(URL)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["pagination"]["total_items"] == 3
        newest = body["items"][0]
        assert (newest["old_price_cents"], newest["new_price_cents"]) == (1200, 900)
        assert newest["simulated"] is True
        assert newest["source"] == "price-simulator"
        assert newest["product_id"] == ids[0]
        assert newest["sku"] == "A-1"
        assert newest["product_name"] == "Alpha <b>"  # plain text, the UI never renders HTML
        assert [i["changed_at"][:10] for i in body["items"]] == [
            "2026-12-10",
            "2026-12-05",
            "2026-12-01",
        ]


async def test_filters_by_product_source_simulated_and_dates(
    database_settings: Settings, clean_tables: Engine
) -> None:
    ids = await seed(database_settings, clean_tables)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):

        async def total(**params: object) -> int:
            response = await client.get(URL, params=params)
            assert response.status_code == 200
            return int(response.json()["pagination"]["total_items"])

        assert await total(product_id=ids[0]) == 2
        assert await total(product_id=ids[1]) == 1
        assert await total(product_id=999999) == 0
        assert await total(source="file-import") == 2
        assert await total(simulated="true") == 1
        assert await total(simulated="false") == 2
        assert await total(**{"from": "2026-12-05T00:00:00", "to": "2026-12-10T00:00:00"}) == 1
        assert await total(product_id=ids[0], source="file-import") == 1
        paged = await client.get(URL, params={"page_size": 2, "page": 2})
        assert len(paged.json()["items"]) == 1
        for bad in ({"product_id": 0}, {"source": "A B"}, {"simulated": "maybe"}, {"page": 0}):
            assert (await client.get(URL, params=bad)).status_code == 422
        reversed_range = await client.get(
            URL, params={"from": "2026-12-10T00:00:00", "to": "2026-12-01T00:00:00"}
        )
        assert reversed_range.status_code == 422
