"""Catalog read use cases (ARCHITECTURE 3.4). Read-only: no transaction is committed."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import presenters
from app.modules.catalog.categories import CategoryTree, effective_attributes
from app.modules.catalog.errors import CategoryNotFoundError, ProductNotFoundError
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import (
    AttributeSchema,
    CategoryDetailResponse,
    CategoryNode,
    CategoryTreeResponse,
    ProductDetailResponse,
)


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
