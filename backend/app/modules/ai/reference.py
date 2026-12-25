"""Read-only catalog reference data for understanding a request: the attribute schema of a
category (with the values its text attributes have) and the brands sold. Public data only."""

from __future__ import annotations

from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.gateway import ProductName
from app.modules.catalog import CatalogService
from app.modules.catalog.errors import CategoryNotFoundError
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.params import ProductListParams


class CatalogFacts:
    def __init__(self, catalog: CatalogService, listing: ProductListing) -> None:
        self._catalog, self._listing = catalog, listing

    async def attributes(self, category_slug: str) -> list[AttributeInfo]:
        try:
            detail = await self._catalog.category(category_slug)
            values: dict[str, tuple[str, ...]] = {}
            if any(a.data_type == "text" and a.filterable for a in detail.attributes):
                params = ProductListParams(category=category_slug, page_size=1)
                facets = (await self._listing.run(params)).facets
                values = {a.key: tuple(v.value for v in a.values) for a in facets.attributes}
        except CategoryNotFoundError:  # no attribute filter applies; other errors surface
            return []
        return [
            AttributeInfo(
                key=a.key,
                name=a.name,
                data_type=a.data_type,
                unit=a.unit,
                filterable=a.filterable,
                values=values.get(a.key, ()) if a.data_type == "text" else (),
            )
            for a in detail.attributes
        ]

    async def names_version(self) -> str:
        return await self._catalog.active_names_version()

    async def product_names(self) -> tuple[list[ProductName], bool]:
        rows, complete = await self._catalog.active_names()
        return [ProductName(*row) for row in rows], complete

    async def brands(self) -> list[tuple[str, str]]:
        facets = (await self._listing.run(ProductListParams(page_size=1))).facets
        return [(brand.value, brand.label) for brand in facets.brands]

    async def attribute_keys(self, category_slug: str) -> frozenset[str]:
        return frozenset(a.key for a in await self.attributes(category_slug))
