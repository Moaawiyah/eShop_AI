"""Read side of product administration: list, detail and brands (SHOP-042)."""

from __future__ import annotations

from decimal import Decimal
from typing import cast

from sqlalchemy import ColumnElement, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import presenters
from app.modules.catalog.admin_repository import AdminCatalogRepository, escape_like
from app.modules.catalog.admin_schemas import StatusName
from app.modules.catalog.admin_views import (
    AdminBrand,
    AdminPage,
    AdminProduct,
    AdminProductList,
    AdminProductSummary,
)
from app.modules.catalog.errors import ProductNotFoundError
from app.modules.catalog.models import Brand, Category, Product

SpecJson = bool | float | str


def to_json_value(value: Decimal | str | bool) -> SpecJson:
    return float(value) if isinstance(value, Decimal) else value


def summary(product: Product, brand: Brand, category: Category) -> AdminProductSummary:
    return AdminProductSummary(
        id=product.id,
        sku=product.sku,
        slug=product.slug,
        name=product.name,
        brand=brand.name,
        category_id=category.id,
        category_name=category.name,
        price_cents=product.price_cents,
        status=cast(StatusName, product.status),  # the database CHECK limits the values
        updated_at=product.updated_at,
    )


async def detail(repository: AdminCatalogRepository, product: Product) -> AdminProduct:
    brand = await repository.brand_by_id(product.brand_id)
    category = await repository.category(product.category_id)
    if category is None:  # unreachable: the foreign key guarantees it
        raise ProductNotFoundError
    specs = await repository.specs(product.id)
    images = await repository.images(product.id)
    return AdminProduct(
        **summary(product, brand, category).model_dump(),
        description=product.description,
        brand_slug=brand.slug,
        list_price_cents=product.list_price_cents,
        specifications={key: to_json_value(v) for key, (_, v) in sorted(specs.items())},
        images=[presenters.image(i) for i in images],
    )


async def get_product(session: AsyncSession, product_id: int) -> AdminProduct:
    repository = AdminCatalogRepository(session)
    product = await repository.product(product_id)
    if product is None:
        raise ProductNotFoundError
    return await detail(repository, product)


async def list_products(
    session: AsyncSession,
    *,
    q: str | None,
    status: str | None,
    category_id: int | None,
    brand: str | None,
    page: int,
    page_size: int,
) -> AdminProductList:
    repository = AdminCatalogRepository(session)
    conditions: list[ColumnElement[bool]] = []
    if q:
        pattern = f"%{escape_like(q)}%"
        conditions.append(
            or_(
                Product.name.ilike(pattern, escape="\\"),
                Product.sku.ilike(pattern, escape="\\"),
                Product.slug.ilike(pattern, escape="\\"),
            )
        )
    if status:
        conditions.append(Product.status == status)
    if category_id:
        conditions.append(Product.category_id == category_id)
    if brand:
        conditions.append(Brand.slug == brand)
    rows, total = await repository.product_page(conditions, page_size, (page - 1) * page_size)
    return AdminProductList(
        items=[summary(*row) for row in rows],
        pagination=AdminPage(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=(total + page_size - 1) // page_size,
        ),
    )


async def list_brands(session: AsyncSession) -> list[AdminBrand]:
    rows = await AdminCatalogRepository(session).brands()
    return [AdminBrand(slug=b.slug, name=b.name) for b in rows]
