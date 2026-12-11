"""Catalog module: categories, attribute schemas, brands, products, specifications,
images and demo reviews (ARCHITECTURE 3.3), plus back-office administration (SHOP-042).

Public interface for other modules: `CatalogLookup` and `ProductInfo`
(`app.modules.catalog.lookup`); `ProductAdministration` and `CategoryAdministration` for the
admin module (they never commit: the caller audits and commits); request and response models
in `admin_schemas` and `admin_views`.
"""

from app.modules.catalog.admin_categories import CategoryAdministration
from app.modules.catalog.admin_products import ProductAdministration
from app.modules.catalog.lookup import CatalogLookup, ProductInfo

__all__ = ["CatalogLookup", "CategoryAdministration", "ProductAdministration", "ProductInfo"]
