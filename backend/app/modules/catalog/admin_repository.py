"""Back-office catalog persistence (SHOP-042): parameterized SQLAlchemy only; never commits.

Concurrency: product writes lock the product row; category structure writes serialize on one
transaction-level advisory lock; activation takes `FOR SHARE` on its category and archiving
takes `FOR UPDATE`, so a category cannot be archived under a product being activated.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.models import (
    Brand,
    Category,
    CategoryAttribute,
    Product,
    ProductImage,
    ProductSpec,
)

CATEGORY_LOCK = 4_200_001
NOW = func.clock_timestamp()  # advances on every statement: a safe concurrency token


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AdminCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_categories(self) -> None:
        await self.session.execute(select(func.pg_advisory_xact_lock(CATEGORY_LOCK)))

    async def categories(self) -> list[Category]:
        rows = await self.session.scalars(
            select(Category).order_by(Category.id).execution_options(populate_existing=True)
        )
        return list(rows)

    async def category(self, category_id: int, lock: str | None = None) -> Category | None:
        query = (
            select(Category)
            .where(Category.id == category_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            query = query.with_for_update(read=lock == "share")
        return (await self.session.scalars(query)).first()

    async def attributes(self, category_ids: Sequence[int]) -> list[CategoryAttribute]:
        query = select(CategoryAttribute).where(CategoryAttribute.category_id.in_(category_ids))
        query = query.order_by(CategoryAttribute.id).execution_options(populate_existing=True)
        return list(await self.session.scalars(query))

    async def slug_taken(
        self, model: type[Category] | type[Product], slug: str, *, ignore: int
    ) -> bool:
        query = select(model.id).where(model.slug == slug, model.id != ignore)
        return (await self.session.scalar(query)) is not None

    async def sku_taken(self, sku: str) -> bool:
        return (await self.session.scalar(select(Product.id).where(Product.sku == sku))) is not None

    async def count_products(
        self, category_ids: Sequence[int], status: ProductStatus | None = None
    ) -> int:
        query = (
            select(func.count()).select_from(Product).where(Product.category_id.in_(category_ids))
        )
        if status is not None:
            query = query.where(Product.status == status.value)
        return int(await self.session.scalar(query) or 0)

    async def count_active(self, category_ids: Sequence[int]) -> int:
        return await self.count_products(category_ids, ProductStatus.ACTIVE)

    async def apply_attributes(
        self, category_id: int, existing: dict[str, CategoryAttribute], wanted: Sequence[Any]
    ) -> None:
        keep = {a.key for a in wanted}
        for key, old in existing.items():
            if key not in keep:
                await self.session.delete(old)
        await self.session.flush()
        for order, new in enumerate(wanted):
            values = {**new.model_dump(), "sort_order": order}
            current = existing.get(new.key)
            if current is None:
                self.session.add(CategoryAttribute(category_id=category_id, **values))
            else:
                for field, value in values.items():
                    setattr(current, field, value)
        await self.session.flush()

    async def spec_count(self, attribute_id: int) -> int:
        query = (
            select(func.count())
            .select_from(ProductSpec)
            .where(ProductSpec.attribute_id == attribute_id)
        )
        return int(await self.session.scalar(query) or 0)

    async def active_without_spec(self, category_ids: Sequence[int], attribute_id: int) -> int:
        has = select(ProductSpec.product_id).where(
            ProductSpec.attribute_id == attribute_id, ProductSpec.product_id == Product.id
        )
        query = (
            select(func.count())
            .select_from(Product)
            .where(
                Product.category_id.in_(category_ids),
                Product.status == ProductStatus.ACTIVE.value,
                ~has.exists(),
            )
        )
        return int(await self.session.scalar(query) or 0)

    async def touch_category(self, category_id: int, **values: Any) -> datetime:
        query = (
            update(Category)
            .where(Category.id == category_id)
            .values(updated_at=NOW, **values)
            .returning(Category.updated_at)
        )
        return (await self.session.execute(query)).scalar_one()

    async def set_columns(self, category_id: int, **values: Any) -> None:
        """Update columns without bumping `updated_at` (ordering and depth side effects)."""
        await self.session.execute(
            update(Category).where(Category.id == category_id).values(**values)
        )

    async def brand(self, slug: str, name: str) -> Brand:
        """The brand with `slug`, created with `name` when new (an existing name is kept)."""
        await self.session.execute(
            pg_insert(Brand)
            .values(slug=slug, name=name)
            .on_conflict_do_nothing(index_elements=[Brand.slug])
        )
        return (await self.session.scalars(select(Brand).where(Brand.slug == slug))).one()

    async def brand_by_id(self, brand_id: int) -> Brand:
        return (await self.session.scalars(select(Brand).where(Brand.id == brand_id))).one()

    async def brands(self) -> list[Brand]:
        return list(await self.session.scalars(select(Brand).order_by(Brand.name)))

    async def product(self, product_id: int, *, lock: bool = False) -> Product | None:
        query = (
            select(Product)
            .where(Product.id == product_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            query = query.with_for_update()
        return (await self.session.scalars(query)).first()

    async def product_page(
        self, conditions: Sequence[ColumnElement[bool]], limit: int, offset: int
    ) -> tuple[list[tuple[Product, Brand, Category]], int]:
        base = (
            select(Product, Brand, Category)
            .join(Brand, Brand.id == Product.brand_id)
            .join(Category, Category.id == Product.category_id)
            .where(*conditions)
        )
        total = await self.session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await self.session.execute(
            base.order_by(Product.updated_at.desc(), Product.id.desc()).limit(limit).offset(offset)
        )
        return [(p, b, c) for p, b, c in rows], int(total or 0)

    async def specs(
        self, product_id: int
    ) -> dict[str, tuple[CategoryAttribute, Decimal | str | bool]]:
        rows = await self.session.execute(
            select(ProductSpec, CategoryAttribute)
            .join(CategoryAttribute, CategoryAttribute.id == ProductSpec.attribute_id)
            .where(ProductSpec.product_id == product_id)
        )
        found: dict[str, tuple[CategoryAttribute, Decimal | str | bool]] = {}
        for spec, attribute in rows:
            value = (
                spec.value_bool
                if spec.value_bool is not None
                else (spec.value_numeric if spec.value_numeric is not None else spec.value_text)
            )
            found[attribute.key] = (attribute, value if value is not None else "")
        return found

    async def replace_specs(self, product_id: int, rows: list[dict[str, Any]]) -> None:
        await self.session.execute(delete(ProductSpec).where(ProductSpec.product_id == product_id))
        if rows:
            await self.session.execute(pg_insert(ProductSpec), rows)

    async def images(self, product_id: int) -> list[ProductImage]:
        query = select(ProductImage).where(ProductImage.product_id == product_id)
        return list(await self.session.scalars(query.order_by(ProductImage.position)))

    async def replace_images(self, product_id: int, rows: list[dict[str, Any]]) -> None:
        await self.session.execute(
            delete(ProductImage).where(ProductImage.product_id == product_id)
        )
        if rows:
            await self.session.execute(pg_insert(ProductImage), rows)
