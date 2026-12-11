"""Back-office inventory request and response models (SHOP-043). Exact counts are allowed here."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints, field_validator

from app.modules.admin.schemas import AdminPagination, Model
from app.modules.inventory import (
    MAX_ADJUSTMENT,
    MAX_LOW_STOCK_THRESHOLD,
    MAX_NOTE_LENGTH,
    AdjustmentReason,
    Availability,
)

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_NOTE_LENGTH)]


class AdjustmentRequest(Model):
    delta: int = Field(
        ge=-MAX_ADJUSTMENT,
        le=MAX_ADJUSTMENT,
        description="Signed, non-zero change in units (not an absolute level).",
    )
    reason: AdjustmentReason = Field(description="Mandatory reason code.")
    note: Note | None = Field(default=None, description="Optional plain text.")

    @field_validator("delta")
    @classmethod
    def _non_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("delta must not be zero")
        return value

    @field_validator("note")
    @classmethod
    def _plain_text(cls, value: str | None) -> str | None:
        if not value:
            return None
        if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            raise ValueError("note must be plain text")
        return value


class ThresholdRequest(Model):
    low_stock_threshold: int = Field(ge=0, le=MAX_LOW_STOCK_THRESHOLD)


class ProductRef(Model):
    id: int
    sku: str | None
    name: str | None


class StockItemResponse(Model):
    product: ProductRef
    on_hand: int
    low_stock_threshold: int
    status: Availability = Field(description="Same rule as the storefront category.")
    last_movement_at: datetime | None


class StockListResponse(Model):
    items: list[StockItemResponse]
    pagination: AdminPagination


class MovementActor(Model):
    id: int
    email: str
    display_name: str


class MovementResponse(Model):
    id: int
    product: ProductRef
    delta: int
    reason: str = Field(description="`sale`, `cancellation` or `adjustment`.")
    adjustment_reason: str | None
    note: str | None
    actor: MovementActor | None
    order_id: int | None
    created_at: datetime


class MovementListResponse(Model):
    items: list[MovementResponse]
    pagination: AdminPagination


class AdjustmentResponse(Model):
    item: StockItemResponse
    movement: MovementResponse
