"""Order API models. Money is integer USD cents; prices are never accepted from clients and
no card, CVV or bank field exists (FR-PAY-003). Requests forbid unknown fields."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.addresses import PostalAddress

ShippingMethodValue = Literal["standard", "express"]
PaymentOutcomeValue = Literal["approved", "declined", "processing_error"]
OrderStatusValue = Literal[
    "pending_payment",
    "paid",
    "payment_failed",
    "processing",
    "shipped",
    "delivered",
    "cancelled",
    "refunded",
]
MAX_ID = 9_223_372_036_854_775_807


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlaceOrderRequest(Model):
    shipping_address: PostalAddress | None = Field(
        default=None, description="Inline address; exclusive with `address_id`."
    )
    address_id: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        le=MAX_ID,
        description="One of the customer's saved addresses; exclusive with `shipping_address`.",
    )
    shipping_method: ShippingMethodValue
    payment_outcome: PaymentOutcomeValue = Field(
        description="The simulated payment result the customer chooses; no card data exists."
    )
    expected_total_cents: int = Field(
        strict=True,
        ge=0,
        le=2_000_000_000,
        description="Total (subtotal plus shipping) the customer confirmed, in USD cents.",
    )

    @model_validator(mode="after")
    def _exactly_one_address(self) -> Self:
        if (self.shipping_address is None) == (self.address_id is None):
            raise ValueError("send exactly one of shipping_address and address_id")
        return self


class OrderItemResponse(Model):
    sku: str
    product_name: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int


class OrderResponse(Model):
    order_number: str
    status: OrderStatusValue
    created_at: datetime
    items: list[OrderItemResponse]
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    shipping_method: ShippingMethodValue
    shipping_address: PostalAddress
    tracking_number: str | None = Field(description="Simulated tracking number, once paid.")
    payment_outcome: PaymentOutcomeValue | None = Field(
        description="Outcome of the last simulated payment attempt."
    )


class TimelineEntry(Model):
    code: str = Field(description="An order status, or `out_for_delivery` (projected only).")
    label: str
    at: datetime = Field(description="When it happened, or the simulated estimate.")
    occurred: bool
    simulated: bool = Field(description="True for projected steps: display-only estimates.")
    note: str | None = None


class OrderDetailResponse(OrderResponse):
    timeline: list[TimelineEntry]
    cancellable: bool = Field(description="Whether `POST /orders/{order_number}/cancel` applies.")


class OrderSummary(Model):
    order_number: str
    status: OrderStatusValue
    created_at: datetime
    total_cents: int
    item_count: int = Field(description="Total units in the order.")
    tracking_number: str | None


class OrderPagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class OrderListResponse(Model):
    items: list[OrderSummary]
    pagination: OrderPagination
