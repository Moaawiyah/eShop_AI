"""Sales analytics response models (FR-ADM-013). Money is integer cents; extras rejected."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalyticsPreset = Literal["7d", "30d", "90d", "365d"]
Granularity = Literal["day", "week"]
GranularityChoice = Literal["auto", "day", "week"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalyticsWindow(Model):
    preset: AnalyticsPreset | Literal["custom"]
    start: dt.date = Field(description="First UTC day, inclusive.")
    end: dt.date = Field(description="Last UTC day, inclusive (never after today).")
    days: int


class TrendPoint(Model):
    bucket_start: dt.date = Field(description="UTC day, or the Monday of the ISO week.")
    revenue_cents: int
    order_count: int


class Comparison(Model):
    start: dt.date
    end: dt.date
    revenue_cents: int
    order_count: int
    revenue_change_pct: float | None = Field(
        description="(current - previous) / previous in percent, 1 decimal; null if previous is 0."
    )
    order_count_change_pct: float | None


class TopProduct(Model):
    product_id: int
    sku: str = Field(description="SKU on the most recent order line in the range.")
    name: str = Field(description="Name on the most recent order line in the range.")
    units: int
    revenue_cents: int = Field(description="Sum of line totals (shipping excluded).")


class TopProducts(Model):
    by_revenue: list[TopProduct]
    by_units: list[TopProduct]


class CategoryPerformance(Model):
    category_id: int
    name: str
    revenue_cents: int
    units: int
    order_count: int


class AnalyticsResponse(Model):
    window: AnalyticsWindow
    granularity: Granularity
    generated_at: dt.datetime
    revenue_cents: int
    order_count: int
    trend: list[TrendPoint] = Field(description="Zero-filled; one point per bucket.")
    comparison: Comparison | None = Field(description="Only when `compare=true`.")
    top_products: TopProducts
    categories: list[CategoryPerformance]
