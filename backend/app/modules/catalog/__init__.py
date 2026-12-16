"""Catalog module: categories, attribute schemas, brands, products, specifications,
images and demo reviews (ARCHITECTURE 3.3), plus back-office administration (SHOP-042).

Public interface for other modules: `CatalogLookup` and `ProductInfo`
(`app.modules.catalog.lookup`); `ProductAdministration` and `CategoryAdministration` for the
admin module (they never commit: the caller audits and commits); request and response models
in `admin_schemas` and `admin_views`. The import interface (SHOP-055) is `CatalogImportWriter`
with the types in `import_models` and `ImportDirectory` (category and specification checks);
price synchronization (SHOP-059) uses `CatalogPriceSync`.
`ProductImageIngest` records a worker-ingested remote image with its provenance (SHOP-062).
`PriceHistoryReader` (SHOP-056) reads `price_history` for the back office.
`CatalogService.compare` (SHOP-065) returns a `ProductComparison` for the AI tools (availability
categories only; read-only; sessions are never committed).
"""

from app.modules.catalog.admin_categories import CategoryAdministration
from app.modules.catalog.admin_products import ProductAdministration
from app.modules.catalog.comparison import MAX_COMPARE, ComparisonRow, ProductComparison
from app.modules.catalog.errors import InvalidComparisonError, ProductNotFoundError
from app.modules.catalog.image_ingest import (
    IngestedImageRecord,
    ProductImageIngest,
    source_url_hash,
)
from app.modules.catalog.import_directory import (
    CatalogValidationError,
    ImportCategory,
    ImportDirectory,
)
from app.modules.catalog.import_writer import CatalogImportWriter
from app.modules.catalog.lookup import CatalogLookup, ProductInfo
from app.modules.catalog.price_history import (
    PriceChange,
    PriceChangePage,
    PriceHistoryFilters,
    PriceHistoryReader,
)
from app.modules.catalog.price_sync import (
    SYNCABLE_STATUSES,
    CatalogPriceSync,
    PriceChangedError,
    SyncPrice,
)
from app.modules.catalog.service import CatalogService

__all__ = [
    "MAX_COMPARE",
    "SYNCABLE_STATUSES",
    "CatalogImportWriter",
    "CatalogLookup",
    "CatalogPriceSync",
    "CatalogService",
    "CatalogValidationError",
    "CategoryAdministration",
    "ComparisonRow",
    "ImportCategory",
    "ImportDirectory",
    "IngestedImageRecord",
    "InvalidComparisonError",
    "PriceChange",
    "PriceChangePage",
    "PriceChangedError",
    "PriceHistoryFilters",
    "PriceHistoryReader",
    "ProductAdministration",
    "ProductComparison",
    "ProductImageIngest",
    "ProductInfo",
    "ProductNotFoundError",
    "SyncPrice",
    "source_url_hash",
]
