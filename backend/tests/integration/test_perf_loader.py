"""Performance loader and benchmark against the `_test` database (SHOP-028)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.models import Product, ProductImage
from app.modules.catalog.params import ProductListParams
from app.modules.inventory import Availability, InventoryService
from perf.benchmark import run_benchmark
from perf.dataset import DatasetSize, generate
from perf.loader import load_dataset, row_counts
from perf.scenarios import build_scenarios
from perf.taxonomy import LEAVES, TAXONOMY

pytestmark = pytest.mark.anyio
SIZE = DatasetSize(products=300, customers=10, orders=10)


async def test_load_row_counts_match(session: AsyncSession) -> None:
    dataset = generate(7, SIZE)
    counts = await load_dataset(session, dataset)
    assert counts["products"] == 300
    assert counts["categories"] == len(TAXONOMY) + len(LEAVES)
    assert counts["inventory_items"] == 300
    assert counts["product_images"] == 300
    assert counts["product_reviews"] == sum(len(p["reviews"]) for p in dataset.products)
    assert counts["product_specs"] == sum(len(p["specs"]) for p in dataset.products)


async def test_reload_replaces_previous_data(session: AsyncSession) -> None:
    first = await load_dataset(session, generate(7, SIZE))
    assert await load_dataset(session, generate(7, SIZE)) == first
    smaller = await load_dataset(session, generate(8, DatasetSize(100, 5, 5)))
    assert smaller["products"] == smaller["inventory_items"] == 100
    assert await row_counts(session) == smaller


async def test_loaded_catalog_is_served_by_the_catalog_service(session: AsyncSession) -> None:
    await load_dataset(session, generate(7, SIZE))
    page = await ProductListing(session).run(ProductListParams(category="perf-computers"))
    assert page.pagination.total_items > 0
    assert {item.availability for item in page.items} <= {"in_stock", "low_stock", "out_of_stock"}


async def test_set_stock_many_upserts_and_validates(session: AsyncSession) -> None:
    await load_dataset(session, generate(7, SIZE))
    service = InventoryService(session)
    ids = list((await session.scalars(select(Product.id).order_by(Product.id).limit(3))).all())
    await service.set_stock_many([])
    await service.set_stock_many([(ids[0], 0, 5), (ids[1], 3, 5), (ids[2], 50, 5)])
    await service.set_stock_many([(ids[0], 9, 5)])  # replaces the existing level
    assert await service.availability_for(ids) == {
        ids[0]: Availability.IN_STOCK,
        ids[1]: Availability.LOW_STOCK,
        ids[2]: Availability.IN_STOCK,
    }
    with pytest.raises(ValueError, match="non-negative"):
        await service.set_stock_many([(ids[0], -1, 5)])


@pytest.fixture
async def database(database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    yield database
    await database.dispose()


async def test_benchmark_runs_every_scenario(session: AsyncSession, database: Database) -> None:
    await load_dataset(session, generate(7, SIZE))
    await session.commit()
    report = await run_benchmark(database, 7, warmup=1, iterations=3)
    assert [r["name"] for r in report["results"]] == [s.name for s in build_scenarios(["x"])]
    for result in report["results"]:
        assert result["iterations"] == 3
        assert 0 <= result["min_ms"] <= result["p50_ms"] <= result["p95_ms"] <= result["max_ms"]
    meta = report["metadata"]
    assert meta["dataset_version"] == "perf-v1"
    assert meta["row_counts"]["products"] == 300
    assert meta["postgresql"]


async def test_product_images_use_the_storefront_placeholders(session: AsyncSession) -> None:
    await load_dataset(session, generate(7, SIZE))
    keys = set((await session.scalars(select(ProductImage.storage_key))).all())
    assert keys
    assert all(re.fullmatch(r"demo/placeholders/[a-z-]+\.svg", key) for key in keys)
