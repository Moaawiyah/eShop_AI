"""Read-only catalog tools for the shopping assistant (SHOP-066, ADR-0021)."""

from app.modules.ai.tools.catalog_tools import ProductSearch
from app.modules.ai.tools.registration import register_catalog_tools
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

CATALOG_TOOL_NAMES = frozenset(
    {
        "search_products",
        "get_product",
        "compare_products",
        "list_categories",
        "get_availability",
    }
)

__all__ = [
    "CATALOG_TOOL_NAMES",
    "CompareProductsInput",
    "CompareProductsOutput",
    "GetAvailabilityOutput",
    "GetProductInput",
    "ListCategoriesInput",
    "ListCategoriesOutput",
    "ProductDetailOutput",
    "ProductSearch",
    "SearchProductsInput",
    "SearchProductsOutput",
    "SlugsInput",
    "register_catalog_tools",
]
