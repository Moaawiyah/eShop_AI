"""Audit of the `realworld` catalog (AC-058, AC-059): are all facts sourced, are all photographs
credited, are there no reviews, and how many distinct products and photographs exist? Read-only."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.categories import CategoryRow, CategoryTree
from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.models import (
    Brand,
    Category,
    Product,
    ProductImage,
    ProductReview,
    ProductSpec,
)

SYNTHETIC_SOURCES = ("demo", "perf")


@dataclass(frozen=True, slots=True)
class CatalogAudit:
    active_products: int
    active_with_photograph: int
    brands: int
    products_with_gtin: int
    specification_values: int
    products_without_source: int
    specifications_without_source: int
    photographs_without_credit: int
    hotlinked_photographs: int
    products_with_rating: int
    reviews: int
    synthetic_products: int
    by_department: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def problems(self) -> list[str]:
        """Names of the counters that must be zero and are not."""
        zero = (
            "products_without_source",
            "specifications_without_source",
            "photographs_without_credit",
            "hotlinked_photographs",
            "products_with_rating",
            "reviews",
            "synthetic_products",
        )
        return [name for name in zero if getattr(self, name)]

    def report(self) -> dict[str, object]:
        return {**asdict(self), "problems": self.problems}


class CatalogAuditor:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _count(self, model: type, *where: ColumnElement[bool]) -> int:
        statement = select(func.count()).select_from(model).where(*where)
        return int(await self._session.scalar(statement) or 0)

    async def synthetic_products(self) -> int:
        return await self._count(Product, Product.source.in_(SYNTHETIC_SOURCES))

    async def run(self) -> CatalogAudit:
        active = Product.status == ProductStatus.ACTIVE.value
        has_photo = exists().where(ProductImage.product_id == Product.id)
        unsourced = or_(
            Product.source_url.is_(None),
            Product.source_name.is_(None),
            Product.verified_on.is_(None),
        )
        uncredited = or_(
            ProductImage.license == "",
            ProductImage.attribution == "",
            ProductImage.source_url.is_(None),
            ProductImage.source_page_url.is_(None),
        )
        return CatalogAudit(
            active_products=await self._count(Product, active),
            active_with_photograph=await self._count(Product, active, has_photo),
            brands=await self._count(
                Brand, exists().where(and_(Product.brand_id == Brand.id, active))
            ),
            products_with_gtin=await self._count(Product, active, Product.gtin.is_not(None)),
            specification_values=await self._count(ProductSpec),
            products_without_source=await self._count(Product, unsourced),
            specifications_without_source=await self._count(
                ProductSpec, ProductSpec.source_url.is_(None)
            ),
            photographs_without_credit=await self._count(ProductImage, uncredited),
            hotlinked_photographs=await self._count(
                ProductImage, ProductImage.storage_key.not_like("products/%")
            ),
            products_with_rating=await self._count(Product, Product.rating_count > 0),
            reviews=await self._count(ProductReview),
            synthetic_products=await self.synthetic_products(),
            by_department=await self._departments(active, has_photo),
        )

    async def _departments(
        self, active: ColumnElement[bool], has_photo: ColumnElement[bool]
    ) -> dict[str, dict[str, int]]:
        rows = await self._session.execute(
            select(
                Category.id, Category.parent_id, Category.slug, Category.name, Category.sort_order
            )
        )
        tree = CategoryTree(CategoryRow(*row) for row in rows)
        result = {top.slug: {"products": 0, "with_photograph": 0} for top in tree.children(None)}
        for condition, label in (
            (active, "products"),
            (and_(active, has_photo), "with_photograph"),
        ):
            counts = await self._session.execute(
                select(Product.category_id, func.count())
                .where(condition)
                .group_by(Product.category_id)
            )
            for category_id, count in counts:
                result[tree.top_level(category_id).slug][label] += count
        return result
