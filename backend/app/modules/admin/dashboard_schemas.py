"""Dashboard response models (FR-ADM-012). Money is integer cents; unknown fields rejected."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DashboardPeriod = Literal["7d", "30d", "90d", "all"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExcludedOrders(Model):
    """Orders in the period that are NOT revenue, by status (visible, never summed)."""

    pending_payment: int
    payment_failed: int
    cancelled: int
    refunded: int


class DayRevenue(Model):
    date: dt.date = Field(description="UTC calendar day.")
    revenue_cents: int
    order_count: int


class UrgentProductResponse(Model):
    product_id: int
    sku: str
    name: str
    availability: Literal["low_stock", "out_of_stock"]
    on_hand: int
    low_stock_threshold: int


class InventoryAttention(Model):
    low_stock_count: int
    out_of_stock_count: int
    urgent: list[UrgentProductResponse] = Field(description="Out of stock first, then fewest left.")


class ImportsStatus(Model):
    """Placeholder until the import pipeline ships in M5; never fabricated jobs."""

    status: Literal["not_available"] = "not_available"
    available_from: Literal["M5"] = "M5"


class DashboardResponse(Model):
    period: DashboardPeriod
    window_start: dt.datetime | None = Field(description="Inclusive UTC start; null for `all`.")
    generated_at: dt.datetime
    revenue_cents: int
    order_count: int
    average_order_value_cents: int = Field(
        description="revenue // orders, rounded down; 0 if none."
    )
    excluded_orders: ExcludedOrders
    daily: list[DayRevenue] = Field(description="Revenue orders per UTC day (last 90 days max).")
    inventory: InventoryAttention
    imports: ImportsStatus
