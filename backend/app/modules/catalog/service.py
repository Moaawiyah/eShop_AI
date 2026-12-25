"""Catalog read use cases (ARCHITECTURE 3.4). Read-only: no transaction is committed."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import presenters
from app.modules.catalog.categories import CategoryTree, effective_attributes
from app.modules.catalog.comparison import MAX_COMPARE, ProductComparison, align
from app.modules.catalog.errors import (
    CategoryNotFoundError,
    InvalidComparisonError,
    ProductNotFoundError,
)
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import (
    AttributeSchema,
    CategoryDetailResponse,
    CategoryNode,
    CategoryTreeResponse,
    ProductDetailResponse,
    Specification,
)

MAX_NAMES = 20_000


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
        specs = await self._specifications(tree, product.id, product.category_id)
        summary = presenters.summary(row, images[0] if images else None)
        return ProductDetailResponse(
            **summary.model_dump(),
            sku=product.sku,
            description=product.description,
            category_path=[presenters.category_ref(c) for c in tree.path(product.category_id)],
            specifications=specs,
            images=[presenters.image(i) for i in images],
            reviews=[presenters.review(r) for r in await self._repository.reviews(product.id)],
        )

    async def active_names_version(self) -> str:
        return await self._repository.active_names_version()

    async def active_names(self) -> tuple[list[tuple[str, str, str]], bool]:
        """(slug, name, brand) of the active products (public data), bounded, and whether
        that is all of them."""
        rows = await self._repository.active_names(MAX_NAMES + 1)
        return rows[:MAX_NAMES], len(rows) <= MAX_NAMES

    async def compare(self, slugs: Sequence[str]) -> ProductComparison:
        """Aligned specification rows for one to four distinct active products.

        Public interface for the AI tools. Raises `InvalidComparisonError` for an empty list
        or more than four distinct slugs, `ProductNotFoundError` when any slug is unknown or
        not active. Availability stays a category; no stock number is read or returned.
        """
        unique = list(dict.fromkeys(slugs))
        if not 1 <= len(unique) <= MAX_COMPARE:
            raise InvalidComparisonError(f"Compare one to {MAX_COMPARE} products.")
        found = [await self._repository.active_by_slug(slug) for slug in unique]
        rows = [row for row in found if row is not None]
        if len(rows) != len(unique):
            raise ProductNotFoundError
        tree = await self.tree()
        primary = await self._repository.primary_images([row.product.id for row in rows])
        summaries = [presenters.summary(row, primary.get(row.product.id)) for row in rows]
        specs = [
            await self._specifications(tree, row.product.id, row.product.category_id)
            for row in rows
        ]
        return align(summaries, specs)

    async def _specifications(
        self, tree: CategoryTree, product_id: int, category_id: int
    ) -> list[Specification]:
        """A product's specifications in category attribute order."""
        attributes = await self._repository.attributes([c.id for c in tree.path(category_id)])
        order = {a.id: i for i, a in enumerate(effective_attributes(tree, category_id, attributes))}
        specs = sorted(
            await self._repository.specs(product_id), key=lambda s: order.get(s.attribute.id, 0)
        )
        return [presenters.specification(s.spec, s.attribute) for s in specs]
