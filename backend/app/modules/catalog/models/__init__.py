"""Catalog ORM models (SHOP-024). Private to the catalog module (ARCHITECTURE 3.4)."""

from app.modules.catalog.models.price_history import PriceHistory
from app.modules.catalog.models.product import Product, ProductImage, ProductSpec
from app.modules.catalog.models.review import ProductReview
from app.modules.catalog.models.taxonomy import Brand, Category, CategoryAttribute

__all__ = [
    "Brand",
    "Category",
    "CategoryAttribute",
    "PriceHistory",
    "Product",
    "ProductImage",
    "ProductReview",
    "ProductSpec",
]
