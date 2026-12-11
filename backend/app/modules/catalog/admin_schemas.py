"""Back-office catalog request models (SHOP-042). Strict: unknown fields are rejected and
prices must be JSON integers (cents). Every update carries the `updated_at` read with the
record (optimistic concurrency, ARCHITECTURE 9)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from app.modules.catalog.domain import MAX_PRICE_CENTS

SpecInput = StrictBool | StrictInt | StrictFloat | StrictStr
Cents = Field(gt=0, le=MAX_PRICE_CENTS, description="Integer USD cents.")
Version = Field(description="`updated_at` of the record as last read; a mismatch gives 409.")
StatusName = Literal["draft", "active", "archived"]
DataType = Literal["numeric", "text", "boolean"]


class AdminModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ImageInput(AdminModel):
    url: str = Field(
        max_length=500, description="`/demo/...` asset path or allow-listed https URL."
    )
    alt_text: str = Field(min_length=1, max_length=200)
    attribution: str = Field(min_length=1, max_length=200)
    license: str = Field(default="Unspecified", min_length=1, max_length=80)


class ProductCreate(AdminModel):
    sku: str = Field(min_length=1, max_length=40)
    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    brand: str = Field(min_length=1, max_length=80, description="Brand name; created if new.")
    category_id: int = Field(ge=1, le=9_223_372_036_854_775_807)
    price_cents: StrictInt = Cents
    list_price_cents: StrictInt | None = Field(default=None, gt=0, le=MAX_PRICE_CENTS)
    specifications: dict[str, SpecInput] = Field(default_factory=dict, max_length=50)
    images: list[ImageInput] = Field(default_factory=list, max_length=10)


class ProductUpdate(AdminModel):
    """Only the fields present change; `specifications` and `images` replace the full set."""

    updated_at: datetime = Version
    slug: str | None = Field(default=None, min_length=1, max_length=80)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    brand: str | None = Field(default=None, min_length=1, max_length=80)
    category_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)
    price_cents: StrictInt | None = Field(default=None, gt=0, le=MAX_PRICE_CENTS)
    list_price_cents: StrictInt | None = Field(default=None, gt=0, le=MAX_PRICE_CENTS)
    specifications: dict[str, SpecInput] | None = Field(default=None, max_length=50)
    images: list[ImageInput] | None = Field(default=None, max_length=10)


class ProductStatusChange(AdminModel):
    status: StatusName
    updated_at: datetime = Version


class CategoryCreate(AdminModel):
    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    parent_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)


class CategoryUpdate(AdminModel):
    updated_at: datetime = Version
    slug: str | None = Field(default=None, min_length=1, max_length=80)
    name: str | None = Field(default=None, min_length=1, max_length=80)


class CategoryMove(AdminModel):
    updated_at: datetime = Version
    parent_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)
    position: int = Field(ge=0, le=1000, description="Index among the new siblings; clamped.")


class CategoryVersion(AdminModel):
    updated_at: datetime = Version


class AttributeInput(AdminModel):
    key: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    data_type: DataType
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    filterable: bool = False
    comparable: bool = False
    required: bool = False


class AttributesReplace(AdminModel):
    """The category's own attributes in display order (position = sort order)."""

    updated_at: datetime = Version
    attributes: list[AttributeInput] = Field(max_length=40)
