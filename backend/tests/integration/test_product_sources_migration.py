"""Migration 0025 (SHOP-128): additive source columns, https checks, reversibility."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.catalog_factories import add_category, add_product
from tests.integration.conftest import run_alembic

ADDED = {
    "products": {"source_name", "source_url", "verified_on", "photograph_ref"},
    "product_specs": {"source_url"},
    "product_images": {"source_page_url"},
}


def columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def test_downgrade_drops_only_the_source_columns_and_upgrade_restores_them(
    migrated: Engine,
) -> None:
    before = {table: columns(migrated, table) for table in ADDED}
    try:
        run_alembic(migrated, "downgrade", "0024")
        for table, added in ADDED.items():
            assert columns(migrated, table) == before[table] - added
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert {table: columns(migrated, table) for table in ADDED} == before


@pytest.mark.anyio
async def test_a_source_must_be_an_https_page(session: AsyncSession) -> None:
    product = await add_product(session, await add_category(session))
    await session.commit()
    statement = text("UPDATE products SET source_url = :url WHERE id = :id")
    await session.execute(statement, {"url": "https://maker.example.com/", "id": product.id})
    with pytest.raises(IntegrityError, match="source_url_https"):
        await session.execute(statement, {"url": "javascript:alert(1)", "id": product.id})
