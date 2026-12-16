"""Registration of the five public catalog tools into a registry."""

from __future__ import annotations

from app.integrations.mcp import Scope, ToolRegistry, ToolSpec
from app.modules.ai.tools.catalog_tools import CatalogTools, ProductSearch, safe
from app.modules.ai.tools.schemas import (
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
from app.modules.inventory import InventoryService


def register_catalog_tools(
    registry: ToolRegistry,
    catalog_service: CatalogService,
    inventory_service: InventoryService,
    product_search: ProductSearch,
) -> None:
    """Register the five public tools (scope PUBLIC: anonymous visitors may use them)."""
    tools = CatalogTools(catalog_service, inventory_service, product_search)
    for name, description, input_model, output_model, handler in (
        (
            "search_products",
            "Keyword search over active products with category, brand, price and availability"
            " filters. Returns product cards with prices in USD cents.",
            SearchProductsInput,
            SearchProductsOutput,
            tools.search_products,
        ),
        (
            "get_product",
            "Details and specifications of one active product by slug.",
            GetProductInput,
            ProductDetailOutput,
            tools.get_product,
        ),
        (
            "compare_products",
            "Aligned specifications of two to four active products by slug.",
            CompareProductsInput,
            CompareProductsOutput,
            tools.compare_products,
        ),
        (
            "list_categories",
            "The category tree with slugs.",
            ListCategoriesInput,
            ListCategoriesOutput,
            tools.list_categories,
        ),
        (
            "get_availability",
            "Availability category (in_stock, low_stock, out_of_stock) of one to four products.",
            SlugsInput,
            GetAvailabilityOutput,
            tools.get_availability,
        ),
    ):
        registry.register(
            ToolSpec(
                name=name,
                description=description,
                input_model=input_model,
                output_model=output_model,
                handler=safe(handler),
                required_scope=Scope.PUBLIC,
            )
        )
