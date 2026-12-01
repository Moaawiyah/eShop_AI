"""Database constraints enforce the catalog rules (SHOP-024, ARCHITECTURE 7.3)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Category, ProductReview, ProductSpec
from app.modules.inventory import Availability, InventoryService, availability_of, availability_rows
from tests.integration.catalog_factories import add_attribute, add_category, add_product

pytestmark = pytest.mark.anyio


async def expect_violation(session: AsyncSession, constraint: str) -> None:
    with pytest.raises(IntegrityError) as error:
        await session.flush()
    assert constraint in str(error.value.orig)
    await session.rollback()


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"price_cents": -1}, "ck_products_price_non_negative"),
        ({"price_cents": 1000, "list_price_cents": 999}, "ck_products_list_price_valid"),
        ({"status": "deleted"}, "ck_products_status_allowed"),
        ({"slug": "Bad Slug"}, "ck_products_slug_format"),
        ({"gtin": "12ab"}, "ck_products_gtin_format"),
        ({"rating_count": 1}, "ck_products_rating_consistent"),
        ({"rating_count": 1, "rating_average": Decimal("5.5")}, "ck_products_rating_average_range"),
    ],
)
async def test_product_checks(
    session: AsyncSession, values: dict[str, Any], constraint: str
) -> None:
    category = await add_category(session)
    with pytest.raises(IntegrityError) as error:
        await add_product(session, category, **values)
    assert constraint in str(error.value.orig)


async def test_unique_sku_slug_and_source_identifier(session: AsyncSession) -> None:
    category = await add_category(session)
    first = await add_product(session, category, sku="SKU-1", slug="one", external_id="e1")
    first_id = first.id  # attributes expire after rollback; no implicit IO in async code
    await session.commit()
    for values, constraint in [
        ({"sku": "SKU-1", "slug": "two", "external_id": "e2"}, "uq_products_sku"),
        ({"sku": "SKU-2", "slug": "one", "external_id": "e2"}, "uq_products_slug"),
        ({"sku": "SKU-3", "slug": "three", "external_id": "e1"}, "uq_products_source_external_id"),
    ]:
        category = (await session.execute(select(Category))).scalar_one()
        with pytest.raises(IntegrityError) as error:
            await add_product(session, category, **values)
        assert constraint in str(error.value.orig)
        await session.rollback()
    assert first_id == 1


async def test_category_tree_rules(session: AsyncSession) -> None:
    root = await add_category(session, "audio")
    child = await add_category(session, "headphones", root)
    assert child.depth == 1
    session.add(Category(slug="orphan", name="Orphan", parent_id=None, depth=1))
    await expect_violation(session, "ck_categories_root_depth")


async def test_spec_holds_exactly_one_value(session: AsyncSession) -> None:
    category = await add_category(session)
    attribute = await add_attribute(session, category)
    product = await add_product(session, category)
    session.add(
        ProductSpec(
            product_id=product.id,
            attribute_id=attribute.id,
            value_numeric=Decimal(16),
            value_text="16",
        )
    )
    await expect_violation(session, "ck_product_specs_one_value")


async def test_review_rating_range_and_restricted_deletes(session: AsyncSession) -> None:
    category = await add_category(session)
    product = await add_product(session, category)
    session.add(
        ProductReview(
            product_id=product.id,
            author_display_name="Demo shopper A",
            rating=6,
            title="t",
            body="b",
            is_demo=True,
            source="demo",
            external_id="r1",
            created_at=product.created_at,
        )
    )
    await expect_violation(session, "ck_product_reviews_rating_range")
    category = await add_category(session, "tvs")
    await add_product(session, category)
    await session.commit()
    with pytest.raises(IntegrityError, match="fk_products_category_id_categories"):
        await session.execute(delete(Category).where(Category.id == category.id))


async def test_stock_cannot_be_negative(session: AsyncSession) -> None:
    category = await add_category(session)
    product = await add_product(session, category)
    with pytest.raises(ValueError, match="non-negative"):
        await InventoryService(session).set_stock(product.id, -1, 5)


@pytest.mark.parametrize(("on_hand", "threshold"), [(0, 5), (1, 5), (5, 5), (6, 5), (1, 0)])
async def test_sql_availability_matches_the_domain_rule(
    session: AsyncSession, on_hand: int, threshold: int
) -> None:
    category = await add_category(session)
    product = await add_product(session, category)
    service = InventoryService(session)
    await service.set_stock(product.id, on_hand, threshold)
    await service.set_stock(product.id, on_hand, threshold)  # upsert is idempotent
    rows = availability_rows()
    sql_value = (await session.execute(select(rows.c.availability))).scalar_one()
    assert sql_value == availability_of(on_hand, threshold).value
    assert (await service.availability_for([product.id, 999])) == {
        product.id: availability_of(on_hand, threshold),
        999: Availability.OUT_OF_STOCK,
    }
    assert set(rows.c.keys()) == {"product_id", "availability"}  # never a stock count
