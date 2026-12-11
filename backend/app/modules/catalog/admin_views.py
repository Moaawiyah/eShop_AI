"""Back-office catalog response models (SHOP-042). Exact stock is allowed here only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.catalog.admin_schemas import DataType, StatusName
from app.modules.catalog.schemas import Image


class AdminView(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminPage(AdminView):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class AdminProductSummary(AdminView):
    id: int
    sku: str
    slug: str
    name: str
    brand: str
    category_id: int
    category_name: str
    price_cents: int
    status: StatusName
    updated_at: datetime


class AdminProductList(AdminView):
    items: list[AdminProductSummary]
    pagination: AdminPage


class AdminProduct(AdminProductSummary):
    description: str
    brand_slug: str
    list_price_cents: int | None
    specifications: dict[str, bool | float | str]
    images: list[Image]
    on_hand: int | None = Field(default=None, description="Exact stock (back office only).")


class AdminBrand(AdminView):
    slug: str
    name: str


class AdminAttribute(AdminView):
    key: str
    name: str
    data_type: DataType
    unit: str | None
    filterable: bool
    comparable: bool
    required: bool


class AdminCategory(AdminView):
    id: int
    parent_id: int | None
    slug: str
    name: str
    depth: int
    sort_order: int
    archived: bool
    updated_at: datetime
    attributes: list[AdminAttribute] = Field(description="Own attributes (not inherited).")
    children: list[AdminCategory]


class AdminCategoryTree(AdminView):
    items: list[AdminCategory]


@dataclass(frozen=True, slots=True)
class Written[T]:
    """A write use case's result: the new view and the audit `{field: {before, after}}`.

    Empty `changes` means a no-op: the caller must not record an audit entry."""

    view: T
    changes: dict[str, dict[str, Any]]
