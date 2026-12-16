"""Demo data seeder against PostgreSQL (SHOP-025, AC-005)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.model_registry import metadata
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.models import Category, Product, ProductReview
from app.modules.catalog.seeding import CatalogSeeder, SeedSummary
from app.modules.inventory import Availability, InventoryService

TABLES = (
    "categories",
    "category_attributes",
    "brands",
    "products",
    "product_specs",
    "product_images",
    "product_reviews",
    "inventory_items",
)

Snapshot = dict[str, list[tuple[Any, ...]]]


async def snapshot(session: AsyncSession) -> Snapshot:
    result: Snapshot = {}
    for name in TABLES:
        table = metadata.tables[name]
        query = select(table).order_by(*table.primary_key.columns)
        result[name] = [tuple(row) for row in (await session.execute(query)).all()]
    await session.rollback()  # end the read transaction; the seeder opens its own
    return result


async def seed(session: AsyncSession) -> SeedSummary:
    return await CatalogSeeder(session).seed()


def without_stock_times(data: Snapshot) -> Snapshot:
    items = metadata.tables["inventory_items"].columns.keys().index("updated_at")
    trimmed = [row[:items] + row[items + 1 :] for row in data["inventory_items"]]
    return {**data, "inventory_items": trimmed}


@pytest.mark.anyio
async def test_seed_counts_and_acceptance(session: AsyncSession) -> None:
    summary = await seed(session)
    products = load_demo_dataset().products
    assert summary == SeedSummary(
        categories=45, attributes=summary.attributes, brands=summary.brands,
        products=len(products), active_products=summary.active_products,
        reviews=sum(len(p.reviews) for p in products),
    )  # fmt: skip
    assert summary.active_products >= 500  # AC-027
    parents = {
        row.id: row.parent_id
        for row in await session.execute(select(Category.id, Category.parent_id))
    }
    active = (
        await session.execute(select(Product.category_id).where(Product.status == "active"))
    ).scalars()
    roots = set()
    for category_id in active:
        while parents[category_id] is not None:
            category_id = parents[category_id]
        roots.add(category_id)
    assert len(roots) == 8
    for name, expected in (
        ("products", summary.products),
        ("product_reviews", summary.reviews),
        ("inventory_items", summary.products),
    ):
        count = (
            await session.execute(select(func.count()).select_from(metadata.tables[name]))
        ).scalar_one()
        assert count == expected


@pytest.mark.anyio
async def test_seeding_twice_yields_identical_data(session: AsyncSession) -> None:
    first_summary = await seed(session)
    first = await snapshot(session)
    assert await seed(session) == first_summary
    assert await snapshot(session) == first


@pytest.mark.anyio
async def test_fresh_reseed_matches_first_run(session: AsyncSession, clean_tables: Engine) -> None:
    await seed(session)
    first = await snapshot(session)
    tables = ", ".join(table.name for table in metadata.sorted_tables)
    with clean_tables.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    await seed(session)
    assert without_stock_times(await snapshot(session)) == without_stock_times(first)


@pytest.mark.anyio
async def test_modified_demo_product_is_restored(session: AsyncSession) -> None:
    await seed(session)
    first = await snapshot(session)
    async with session.begin():
        await session.execute(
            update(Product)
            .where(Product.external_id == "demo-0001")
            .values(name="Tampered", price_cents=1, status="archived", search_text="x")
        )
        await session.execute(text("DELETE FROM product_specs WHERE product_id = 1"))
        await session.execute(text("UPDATE inventory_items SET on_hand = 0 WHERE product_id = 1"))
    await seed(session)
    after = await snapshot(session)
    assert without_stock_times(after) == without_stock_times(first)


@pytest.mark.anyio
async def test_product_removed_from_dataset_is_archived(session: AsyncSession) -> None:
    await seed(session)
    dataset = load_demo_dataset()
    removed = next(p for p in dataset.products if p.status.value == "active")
    smaller = type(dataset)(
        dataset.categories,
        tuple(p for p in dataset.products if p is not removed),
        dataset.schemas,
    )
    summary = await CatalogSeeder(session, smaller).seed()
    assert summary.products == len(dataset.products) - 1
    status = (
        await session.execute(
            select(Product.status).where(Product.external_id == removed.external_id)
        )
    ).scalar_one()
    assert status == "archived"
    assert (await session.execute(select(func.count()).select_from(Product))).scalar_one() == len(
        dataset.products
    )


@pytest.mark.anyio
async def test_reviews_are_demo_and_aggregates_match(session: AsyncSession) -> None:
    await seed(session)
    assert (
        await session.execute(select(func.count()).where(ProductReview.is_demo.is_(False)))
    ).scalar_one() == 0
    reviews = (
        await session.execute(
            select(
                Product.rating_count,
                Product.rating_average,
                func.count(ProductReview.id),
                func.avg(ProductReview.rating),
            )
            .select_from(Product)
            .outerjoin(ProductReview, ProductReview.product_id == Product.id)
            .group_by(Product.id)
        )
    ).all()
    assert len(reviews) == len(load_demo_dataset().products)
    for count, average, actual_count, actual_average in reviews:
        assert count == actual_count
        if actual_count:
            assert abs(average - Decimal(actual_average)) <= Decimal("0.005")
        else:
            assert average is None


@pytest.mark.anyio
async def test_every_availability_category_exists(session: AsyncSession) -> None:
    await seed(session)
    ids = list((await session.execute(select(Product.id))).scalars())
    availability = await InventoryService(session).availability_for(ids)
    assert set(availability.values()) == set(Availability)


@pytest.mark.anyio
async def test_search_text_contains_brand_and_spec_value(session: AsyncSession) -> None:
    await seed(session)
    text_value = (
        await session.execute(select(Product.search_text).where(Product.external_id == "demo-0001"))
    ).scalar_one()
    assert "Vexel" in text_value
    assert "16 GB" in text_value
    assert "165 Hz" in text_value
