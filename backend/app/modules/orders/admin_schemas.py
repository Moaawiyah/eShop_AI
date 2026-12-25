"""Back-office order API models (FR-ADM-008). The account's email and name are masked in the list
and the detail (FR-ADM-009, SECURITY 7.4); fulfilment uses the shipping address. No card, CVV or
bank field exists (FR-PAY-003). Requests forbid unknown fields."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.addresses import PostalAddress
from app.modules.orders.schemas import (
    OrderItemResponse,
    OrderPagination,
    OrderStatusValue,
    PaymentOutcomeValue,
    ShippingMethodValue,
    TimelineEntry,
)

# One line of plain text: control characters (including newlines) are rejected.
TransitionNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00-\x1f\x7f]*$"),
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TransitionRequest(Model):
    status: OrderStatusValue = Field(
        description="Target status: processing, shipped, delivered or cancelled."
    )
    note: TransitionNote | None = Field(
        default=None, description="Plain text, at most 200 characters; shown on the timeline."
    )


class AdminOrderCustomer(Model):
    """The account that placed the order; `id` opens its customer page."""

    id: int
    masked_email: str = Field(description="e.g. `j***@example.test`.")
    masked_name: str = Field(description="e.g. `A*** L***`.")


class AdminOrderSummary(Model):
    order_number: str
    status: OrderStatusValue
    created_at: datetime
    total_cents: int
    item_count: int
    tracking_number: str | None
    customer: AdminOrderCustomer | None = Field(
        description="Masked. None only if the account is gone."
    )


class AdminOrderListResponse(Model):
    items: list[AdminOrderSummary]
    pagination: OrderPagination


class PaymentAttemptResponse(Model):
    outcome: PaymentOutcomeValue
    amount_cents: int
    reference: str = Field(description="Simulator reference; not a real payment reference.")
    created_at: datetime


class AdminOrderDetail(Model):
    order_number: str
    status: OrderStatusValue
    created_at: datetime
    customer: AdminOrderCustomer | None = Field(description="Masked, as in the list.")
    items: list[OrderItemResponse]
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    shipping_method: ShippingMethodValue
    shipping_address: PostalAddress
    tracking_number: str | None
    payments: list[PaymentAttemptResponse]
    timeline: list[TimelineEntry]
    allowed_transitions: list[OrderStatusValue] = Field(
        description="Statuses an administrator may move the order to now."
    )
