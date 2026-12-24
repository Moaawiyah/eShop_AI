"""Catalog API response models (ARCHITECTURE 8). Customer-facing: availability is
a category, never a stock count (FR-CAT-010, AC-029)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

AvailabilityValue = Literal["in_stock", "low_stock", "out_of_stock"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoryRef(Model):
    slug: str
    name: str


class CategoryNode(Model):
    slug: str
    name: str
    children: list[CategoryNode]


class CategoryTreeResponse(Model):
    items: list[CategoryNode]


class AttributeSchema(Model):
    key: str
    name: str
    data_type: Literal["numeric", "text", "boolean"]
    unit: str | None
    filterable: bool
    comparable: bool


class CategoryDetailResponse(Model):
    slug: str
    name: str
    path: list[CategoryRef] = Field(description="Breadcrumb from the top level to this category.")
    children: list[CategoryRef]
    attributes: list[AttributeSchema] = Field(description="Own and inherited attributes.")


class BrandRef(Model):
    slug: str
    name: str


class Image(Model):
    url: str = Field(
        description="Site-relative path, or an https URL of an allow-listed image host."
    )
    alt_text: str
    license: str
    attribution: str
    source_page_url: str | None = Field(
        default=None, description="Page that states the author and licence, for a photograph."
    )


class RatingSummary(Model):
    average: float | None = Field(
        description="Mean of the demo reviews, 1 to 5; null in the `realworld` profile."
    )
    count: int


class ProductSummary(Model):
    product_id: int = Field(description="Identifier used by the cart and wishlist endpoints.")
    slug: str
    name: str
    brand: BrandRef
    category: CategoryRef
    price_cents: int = Field(description="Price in USD cents.")
    list_price_cents: int | None = Field(description="Reference price in USD cents, if any.")
    availability: AvailabilityValue
    rating: RatingSummary
    image: Image | None


class Pagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int
    total_items_capped: bool = Field(
        default=False,
        description=(
            "True when the keywords matched more products than a search keeps: results,"
            " counts and facets then cover only the most relevant matches."
        ),
    )


class FacetValue(Model):
    value: str = Field(description="Query parameter value that selects this option.")
    label: str
    count: int = Field(description="Results if this value is selected (other facets applied).")


class PriceRange(Model):
    min_cents: int | None
    max_cents: int | None


class AttributeFacet(Model):
    key: str = Field(description="Filter with `attr.<key>` (or `.min`/`.max` when numeric).")
    name: str
    data_type: Literal["numeric", "text", "boolean"]
    unit: str | None
    values: list[FacetValue]


class Facets(Model):
    categories: list[FacetValue] = Field(description="Subcategories of the current category.")
    brands: list[FacetValue]
    availability: list[FacetValue]
    rating: list[FacetValue] = Field(
        description="`rating_min` thresholds; empty in the `realworld` profile (no ratings)."
    )
    price: PriceRange
    attributes: list[AttributeFacet] = Field(description="Only when a category is selected.")


class ProductListResponse(Model):
    items: list[ProductSummary]
    pagination: Pagination
    facets: Facets


class Specification(Model):
    key: str
    name: str
    value: StrictBool | float | str
    unit: str | None
    display: str = Field(description="Formatted value with unit, e.g. `16 GB`.")
    source_url: str | None = Field(
        default=None, description="Page the value was verified against (`realworld` profile)."
    )


class Review(Model):
    author_display_name: str
    rating: int
    title: str
    body: str
    created_at: datetime
    is_demo: bool = Field(description="Synthetic demo review (FR-REV-002).")


class DataSource(Model):
    """Where a real product was verified (FR-PDP-003, FR-IMP-026)."""

    name: str
    url: str
    verified_on: date


class ProductDetailResponse(ProductSummary):
    sku: str
    description: str
    category_path: list[CategoryRef]
    specifications: list[Specification]
    images: list[Image]
    reviews: list[Review] = Field(description="Most recent reviews first, at most 20.")
    data_source: DataSource | None = Field(
        default=None, description="Set for verified real products; null for synthetic ones."
    )
    mpn: str | None = Field(default=None, description="Manufacturer part or model number.")
    gtin: str | None = Field(default=None, description="GTIN, EAN or UPC, when verified.")
