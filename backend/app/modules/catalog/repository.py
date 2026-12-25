"""Catalog read queries (ADR-0011): SQLAlchemy expressions with bound parameters only.

Listings join the inventory module's read-only availability selectable;
customers only ever see active products.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.categories import AttributeRow, CategoryRow
from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.models import (
    Brand,
    Category,
    CategoryAttribute,
    Product,
    ProductImage,
    ProductReview,
    ProductSpec,
)
from app.modules.inventory import Availability, availability_rows

MAX_REVIEWS = 20
NAME_BATCH = 1_000


@dataclass(frozen=True, slots=True)
class ProductRow:
    product: Product
    brand_slug: str
    brand_name: str
    category_slug: str
    category_name: str
    availability: str


@dataclass(frozen=True, slots=True)
class SpecRow:
    spec: ProductSpec
    attribute: CategoryAttribute


def summary_select() -> Select[Product, str, str, str, str, Any]:
    """Active products with brand, category and availability columns."""
    availability = availability_rows()
    return (
        select(
            Product,
            Brand.slug,
            Brand.name,
            Category.slug,
            Category.name,
            func.coalesce(availability.c.availability, Availability.OUT_OF_STOCK.value),
        )
        .join(Brand, Brand.id == Product.brand_id)
        .join(Category, Category.id == Product.category_id)
        .outerjoin(availability, availability.c.product_id == Product.id)
        .where(Product.status == ProductStatus.ACTIVE.value)
    )


class CatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def categories(self) -> list[CategoryRow]:
        rows = await self._session.execute(
            select(
                Category.id, Category.parent_id, Category.slug, Category.name, Category.sort_order
            ).where(Category.archived_at.is_(None))  # archived categories are not public
        )
        return [CategoryRow(*row) for row in rows]

    async def attributes(self, category_ids: Sequence[int]) -> list[AttributeRow]:
        a = CategoryAttribute
        rows = await self._session.execute(
            select(
                a.id,
                a.category_id,
                a.key,
                a.name,
                a.data_type,
                a.unit,
                a.filterable,
                a.comparable,
                a.sort_order,
                a.required,
            ).where(a.category_id.in_(category_ids))
        )
        return [AttributeRow(*cast(Any, row)) for row in rows]

    async def count(self, conditions: Sequence[ColumnElement[bool]]) -> int:
        query = summary_select().where(*conditions).subquery()
        return (await self._session.execute(select(func.count()).select_from(query))).scalar_one()

    async def page(
        self,
        conditions: Sequence[ColumnElement[bool]],
        order_by: Sequence[ColumnElement[Any]],
        limit: int,
        offset: int,
    ) -> list[ProductRow]:
        query = summary_select().where(*conditions).order_by(*order_by).limit(limit).offset(offset)
        return [ProductRow(*row) for row in await self._session.execute(query)]

    async def matching_ids(self, conditions: Sequence[ColumnElement[bool]]) -> set[int]:
        query = select(Product.id).where(Product.status == ProductStatus.ACTIVE.value, *conditions)
        return set((await self._session.scalars(query)).all())

    async def by_ids(self, ids: Sequence[int]) -> list[ProductRow]:
        """Active products in the given order."""
        rows = await self._session.execute(summary_select().where(Product.id.in_(ids)))
        by_id = {row[0].id: ProductRow(*row) for row in rows}
        return [by_id[i] for i in ids if i in by_id]

    async def active_by_slug(self, slug: str) -> ProductRow | None:
        query = summary_select().where(Product.slug == slug)
        row = (await self._session.execute(query)).first()
        return ProductRow(*row) if row else None

    async def active_names_version(self) -> str:
        """A digest, computed by the database, of everything `active_names` returns."""
        text = func.concat_ws("|", Product.slug, Product.name, Brand.name)
        query = (
            select(func.count(), func.sum(func.hashtextextended(text, Product.id)))
            .select_from(Product)
            .join(Brand, Brand.id == Product.brand_id)
            .where(Product.status == ProductStatus.ACTIVE.value)
        )
        count, digest = (await self._session.execute(query)).one()
        return f"{count}:{digest}"

    async def active_names(self, limit: int) -> list[tuple[str, str, str]]:
        """(slug, name, brand name) of active products, in a stable order. Read in batches,
        so that a large catalog does not hold the event loop."""
        query = (
            select(Product.slug, Product.name, Brand.name)
            .join(Brand, Brand.id == Product.brand_id)
            .where(Product.status == ProductStatus.ACTIVE.value)
            .order_by(Product.id)
            .limit(limit)
        )
        rows: list[tuple[str, str, str]] = []
        result = await self._session.stream(query.execution_options(yield_per=NAME_BATCH))
        async for batch in result.partitions():
            rows += [(slug, name, brand) for slug, name, brand in batch]
        return rows

    async def primary_images(self, product_ids: Sequence[int]) -> dict[int, ProductImage]:
        rows = await self._session.scalars(
            select(ProductImage)
            .where(ProductImage.product_id.in_(product_ids))
            .order_by(ProductImage.product_id, ProductImage.position)
            .ext(distinct_on(ProductImage.product_id))
        )
        return {image.product_id: image for image in rows}

    async def images(self, product_id: int) -> Sequence[ProductImage]:
        query = select(ProductImage).where(ProductImage.product_id == product_id)
        return (await self._session.scalars(query.order_by(ProductImage.position))).all()

    async def specs(self, product_id: int) -> list[SpecRow]:
        query = (
            select(ProductSpec, CategoryAttribute)
            .join(CategoryAttribute, CategoryAttribute.id == ProductSpec.attribute_id)
            .where(ProductSpec.product_id == product_id)
        )
        return [SpecRow(*row) for row in await self._session.execute(query)]

    async def reviews(self, product_id: int) -> Sequence[ProductReview]:
        query = (
            select(ProductReview)
            .where(ProductReview.product_id == product_id)
            .order_by(ProductReview.created_at.desc(), ProductReview.id.desc())
            .limit(MAX_REVIEWS)
        )
        return (await self._session.scalars(query)).all()
