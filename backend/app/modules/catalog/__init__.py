"""Catalog module: categories, attribute schemas, brands, products, specifications,
images and demo reviews (ARCHITECTURE 3.3). Search and facets follow in SHOP-027.

Public interface for other modules: `CatalogLookup` and `ProductInfo`
(`app.modules.catalog.lookup`).
"""

from app.modules.catalog.lookup import CatalogLookup, ProductInfo

__all__ = ["CatalogLookup", "ProductInfo"]
