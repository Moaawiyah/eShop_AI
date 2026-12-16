"""Price history API models (SHOP-056, FR-IMP-010, AC-025). Money is integer cents (USD)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PriceChangeResponse(Model):
    id: int
    product_id: int
    sku: str
    product_name: str = Field(description="Plain text; render as text.")
    old_price_cents: int
    new_price_cents: int
    source: str
    simulated: bool = Field(description="True for demo prices from the price simulator.")
    changed_at: datetime


class PriceHistoryPagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class PriceHistoryListResponse(Model):
    items: list[PriceChangeResponse]
    pagination: PriceHistoryPagination
