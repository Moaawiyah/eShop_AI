"""Catalog read use cases (ARCHITECTURE 3.4). Read-only: no transaction is committed."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import presenters
from app.modules.catalog.categories import CategoryTree, effective_attributes
from app.modules.catalog.errors import CategoryNotFoundError, ProductNotFoundError
from app.modules.catalog.models import Product
from app.modules.catalog.params import ProductListParams
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import (
    AttributeSchema,
    CategoryDetailResponse,
    CategoryNode,
    CategoryTreeResponse,
    Pagination,
    ProductDetailResponse,
    ProductListResponse,
)

SORTS: dict[str, list[ColumnElement[Any]]] = {
    "newest": [Product.created_at.desc(), Product.id.desc()],
    "price_asc": [Product.price_cents.asc(), Product.id.asc()],
    "price_desc": [Product.price_cents.desc(), Product.id.desc()],
    "rating": [
        Product.rating_average.desc().nulls_last(),
        Product.rating_count.desc(),
        Product.id.asc(),
    ],
}


class CatalogService:
    def __init__(self, session: AsyncSession) -> None:
        self._repository = CatalogRepository(session)

    async def tree(self) -> CategoryTree:
        return CategoryTree(await self._repository.categories())

    async def category_tree(self) -> CategoryTreeResponse:
        tree = await self.tree()

        def node(category_id: int | None) -> list[CategoryNode]:
            return [
                CategoryNode(slug=c.slug, name=c.name, children=node(c.id))
                for c in tree.children(category_id)
            ]

        return CategoryTreeResponse(items=node(None))

    async def category(self, slug: str) -> CategoryDetailResponse:
        tree = await self.tree()
        row = tree.by_slug.get(slug)
        if row is None:
            raise CategoryNotFoundError
        path = tree.path(row.id)
        attributes = await self._repository.attributes([c.id for c in path])
        return CategoryDetailResponse(
            slug=row.slug,
            name=row.name,
            path=[presenters.category_ref(c) for c in path],
            children=[presenters.category_ref(c) for c in tree.children(row.id)],
            attributes=[
                AttributeSchema.model_validate(a, from_attributes=True)
                for a in effective_attributes(tree, row.id, attributes)
            ],
        )

    async def list_products(self, params: ProductListParams) -> ProductListResponse:
        conditions: list[ColumnElement[bool]] = []
        if params.category is not None:
            tree = await self.tree()
            row = tree.by_slug.get(params.category)
            if row is None:
                raise CategoryNotFoundError
            conditions.append(Product.category_id.in_(tree.subtree_ids(row.id)))
        total = await self._repository.count(conditions)
        rows = await self._repository.page(
            conditions, SORTS[params.sort], params.page_size, params.offset
        )
        images = await self._repository.primary_images([r.product.id for r in rows])
        return ProductListResponse(
            items=[presenters.summary(r, images.get(r.product.id)) for r in rows],
            pagination=Pagination(
                page=params.page,
                page_size=params.page_size,
                total_items=total,
                total_pages=(total + params.page_size - 1) // params.page_size,
            ),
        )

    async def product(self, slug: str) -> ProductDetailResponse:
        row = await self._repository.active_by_slug(slug)
        if row is None:
            raise ProductNotFoundError
        product = row.product
        tree = await self.tree()
        images = await self._repository.images(product.id)
        order = {
            a.id: i
            for i, a in enumerate(
                effective_attributes(
                    tree,
                    product.category_id,
                    await self._repository.attributes(
                        [c.id for c in tree.path(product.category_id)]
                    ),
                )
            )
        }
        specs = sorted(
            await self._repository.specs(product.id), key=lambda s: order.get(s.attribute.id, 0)
        )
        summary = presenters.summary(row, images[0] if images else None)
        return ProductDetailResponse(
            **summary.model_dump(),
            sku=product.sku,
            description=product.description,
            category_path=[presenters.category_ref(c) for c in tree.path(product.category_id)],
            specifications=[presenters.specification(s.spec, s.attribute) for s in specs],
            images=[presenters.image(i) for i in images],
            reviews=[presenters.review(r) for r in await self._repository.reviews(product.id)],
        )
