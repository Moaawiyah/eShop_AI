"""The five read-only catalog tools (FR-AI-020, FR-AI-021). Data comes only from the public
catalog and inventory interfaces; only active products are visible (the catalog guarantees it).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any, Protocol

from app.core.errors import AppError
from app.integrations.mcp import ToolFailedError
from app.modules.ai.tools import mapping
from app.modules.ai.tools.schemas import (
    AttributeFilterInput,
    AvailabilityItem,
    CategoryEntry,
    CompareProductsInput,
    CompareProductsOutput,
    GetAvailabilityOutput,
    GetProductInput,
    ListCategoriesInput,
    ListCategoriesOutput,
    ProductDetailOutput,
    SearchProductsInput,
    SearchProductsOutput,
    SlugsInput,
)
from app.modules.catalog import CatalogService
from app.modules.catalog.params import ProductListParams
from app.modules.catalog.schemas import ProductListResponse
from app.modules.inventory import InventoryService

MAX_CATEGORIES = 200


class ProductSearch(Protocol):
    """`ProductListing` (SHOP-017): keyword search and filtering over active products."""

    async def run(self, params: ProductListParams) -> ProductListResponse: ...


def safe[I, O](handler: Callable[[I], Awaitable[O]]) -> Callable[[I], Awaitable[O]]:
    """Translate catalog errors into safe tool failures (the code and title only)."""

    @wraps(handler)
    async def wrapper(arguments: I) -> O:
        try:
            return await handler(arguments)
        except AppError as error:
            raise ToolFailedError(error.code, error.title) from None

    return wrapper


def _number(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".")


def attribute_params(filters: list[AttributeFilterInput]) -> dict[str, str | list[str]]:
    """The catalog's `attr.<key>`, `attr.<key>.min` and `.max` parameters (values stay strings)."""
    params: dict[str, str | list[str]] = {}
    for item in filters:
        if item.values:
            params[f"attr.{item.key}"] = list(item.values)
        if item.minimum is not None:
            params[f"attr.{item.key}.min"] = _number(item.minimum)
        if item.maximum is not None:
            params[f"attr.{item.key}.max"] = _number(item.maximum)
    return params


class CatalogTools:
    def __init__(
        self, catalog: CatalogService, inventory: InventoryService, search: ProductSearch
    ) -> None:
        self._catalog, self._inventory, self._search = catalog, inventory, search

    async def search_products(self, args: SearchProductsInput) -> SearchProductsOutput:
        params = ProductListParams.model_validate(
            {
                "q": args.query,
                "category": args.category,
                "brand": args.brands,
                "price_min_cents": args.price_min_cents,
                "price_max_cents": args.price_max_cents,
                "availability": args.availability,
                "sort": args.sort,
                "page": args.page,
                "page_size": args.page_size,
                **attribute_params(args.attributes),
            }
        )
        result = await self._search.run(params)
        page = result.pagination
        return SearchProductsOutput(
            items=[mapping.card(p) for p in result.items],
            page=page.page,
            page_size=page.page_size,
            total_items=page.total_items,
            total_pages=page.total_pages,
            total_items_capped=page.total_items_capped,
        )

    async def get_product(self, args: GetProductInput) -> ProductDetailOutput:
        detail = await self._catalog.product(args.slug)  # reviews are never copied
        return ProductDetailOutput(
            **mapping.card(detail).model_dump(),
            sku=detail.sku,
            description=mapping.description(detail.description),
            category_path=[mapping.clean(c.name) for c in detail.category_path],
            specifications=[mapping.specification(s) for s in detail.specifications],
        )

    async def compare_products(self, args: CompareProductsInput) -> CompareProductsOutput:
        result = await self._catalog.compare(args.slugs)
        return CompareProductsOutput(
            products=[mapping.card(p) for p in result.products],
            rows=[mapping.comparison_row(r) for r in result.rows],
        )

    async def list_categories(self, args: ListCategoriesInput) -> ListCategoriesOutput:
        entries: list[CategoryEntry] = []

        def walk(nodes: list[Any], parent: str | None, depth: int) -> None:
            for node in nodes:
                if len(entries) < MAX_CATEGORIES:
                    entries.append(
                        CategoryEntry(
                            slug=node.slug,
                            name=mapping.clean(node.name),
                            parent_slug=parent,
                            depth=depth,
                        )
                    )
                    walk(node.children, node.slug, depth + 1)

        walk((await self._catalog.category_tree()).items, None, 0)
        return ListCategoriesOutput(categories=entries)

    async def get_availability(self, args: SlugsInput) -> GetAvailabilityOutput:
        products = (await self._catalog.compare(args.slugs)).products
        levels = await self._inventory.availability_for([p.product_id for p in products])
        return GetAvailabilityOutput(
            items=[
                AvailabilityItem(
                    product_id=p.product_id,
                    slug=p.slug,
                    name=mapping.clean(p.name),
                    availability=levels[p.product_id].value,
                )
                for p in products
            ]
        )
