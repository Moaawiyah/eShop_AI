"""Public data types of the catalog import interface (SHOP-055, FR-IMP-005/006/008).

The imports module builds `ProductUpsert` values from validated file rows and receives
`RowOutcome` values back; it never sees catalog ORM objects. Text is plain data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from app.modules.catalog.domain import SpecValue


class ImportAction(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    DUPLICATE = "duplicate"  # same GTIN or brand + MPN as another product: skipped
    FAILED = "failed"  # a database conflict (for example a taken SKU): reported, not retried
    PROBABLE_DUPLICATE = "probable_duplicate"  # similar title (SHOP-061): held, never merged


class DuplicateKind(StrEnum):
    GTIN = "gtin"
    BRAND_MPN = "brand_mpn"


@dataclass(frozen=True, slots=True)
class ImportImage:
    url: str
    license: str
    attribution: str
    alt_text: str
    source_page_url: str | None = None  # the page stating author and licence (SHOP-128)


@dataclass(frozen=True, slots=True)
class ProductSource:
    """Where a real product was verified (FR-IMP-026); absent for synthetic files."""

    name: str
    url: str
    verified_on: date


@dataclass(frozen=True, slots=True)
class ProductUpsert:
    row_number: int
    source: str
    external_id: str
    name: str
    description: str | None  # None or empty: an existing description is kept
    brand: str
    category_slug: str
    price_cents: int
    sku: str | None
    gtin: str | None
    mpn: str | None
    status: str  # "draft" or "active"; applies to new products only
    specifications: Mapping[str, SpecValue]
    image: ImportImage | None
    provenance: ProductSource | None = None
    specification_sources: Mapping[str, str] = field(default_factory=dict)  # key -> page URL


@dataclass(frozen=True, slots=True)
class SimilarProduct:
    """The existing product whose title is most similar to an imported row (FR-IMP-009)."""

    product_id: int
    sku: str
    name: str
    price_cents: int
    score: float


@dataclass(frozen=True, slots=True)
class SimilarityPolicy:
    """Fuzzy duplicate detection: titles scoring at least `threshold` (0..1) are held for
    review. Rows in `released` were reviewed as "not a duplicate" and are not checked again."""

    threshold: float
    released: frozenset[int] = frozenset()


@dataclass(frozen=True, slots=True)
class RowOutcome:
    row_number: int
    action: ImportAction
    product_id: int | None = None
    price_changed: bool = False
    duplicate_kind: DuplicateKind | None = None
    matched_sku: str | None = None
    reason: str | None = None
    similar: SimilarProduct | None = None
