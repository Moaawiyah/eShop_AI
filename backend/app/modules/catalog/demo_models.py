"""Typed, immutable structures of the demo dataset (SHOP-025).

Parsing rejects unknown fields and wrong types; the domain functions of
`domain.py` repeat the catalog rules (slugs, SKUs, prices, attribute keys).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from app.modules.catalog.demo_gen.gtin import is_valid_gtin
from app.modules.catalog.domain import (
    AttributeType,
    ProductStatus,
    validate_attribute_key,
    validate_prices,
    validate_sku,
    validate_slug,
)

Text = Annotated[str, Field(min_length=1, max_length=200)]
LongText = Annotated[str, Field(min_length=1, max_length=2000)]


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AttributeDef(Frozen):
    key: str
    name: Text
    data_type: AttributeType
    unit: Annotated[str, Field(min_length=1, max_length=20)] | None
    filterable: StrictBool
    comparable: StrictBool

    _key = field_validator("key")(validate_attribute_key)


class CategoryNode(Frozen):
    slug: str
    name: Text
    attributes: tuple[AttributeDef, ...] = ()
    children: tuple[CategoryNode, ...] = ()

    _slug = field_validator("slug")(validate_slug)


class StockDef(Frozen):
    on_hand: Annotated[StrictInt, Field(ge=0)]
    low_stock_threshold: Annotated[StrictInt, Field(ge=0)]


class ReviewDef(Frozen):
    author: Annotated[str, Field(min_length=1, max_length=80)]
    rating: Annotated[StrictInt, Field(ge=1, le=5)]
    title: Text
    body: LongText


class ProductDef(Frozen):
    external_id: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)]
    sku: str
    slug: str
    name: Text
    brand: Annotated[str, Field(min_length=1, max_length=80)]
    category: Annotated[str, Field(min_length=1, max_length=300)]
    mpn: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    gtin: str | None = None
    description: LongText
    price_cents: StrictInt
    list_price_cents: StrictInt | None = None
    status: ProductStatus
    released_on: date
    stock: StockDef
    specs: dict[str, Any]
    reviews: tuple[ReviewDef, ...] = ()

    _sku = field_validator("sku")(validate_sku)
    _slug = field_validator("slug")(validate_slug)

    @field_validator("gtin")
    @classmethod
    def _gtin(cls, value: str | None) -> str | None:
        if value is not None and not is_valid_gtin(value):
            raise ValueError("gtin must be 8, 12, 13 or 14 digits with a valid check digit")
        return value

    @model_validator(mode="after")
    def _prices(self) -> ProductDef:
        validate_prices(self.price_cents, self.list_price_cents)
        return self

    @property
    def category_slug(self) -> str:
        return self.category.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class FlatCategory:
    slug: str
    name: str
    path: tuple[str, ...]
    sort_order: int
    attributes: tuple[AttributeDef, ...]

    @property
    def depth(self) -> int:
        return len(self.path) - 1

    @property
    def parent_slug(self) -> str | None:
        return self.path[-2] if self.depth else None


@dataclass(frozen=True)
class DemoDataset:
    categories: tuple[FlatCategory, ...]  # parents before children
    products: tuple[ProductDef, ...]
    schemas: Mapping[str, tuple[AttributeDef, ...]]  # category slug -> inherited attributes
