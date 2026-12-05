"""Order API models. Money is integer USD cents; prices are never accepted from clients and
no card, CVV or bank field exists (FR-PAY-003). Requests forbid unknown fields."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.modules.orders.countries import COUNTRY_CODES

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
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
PostalCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=12, pattern=r"^[A-Za-z0-9 -]+$"
    ),
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShippingAddress(Model):
    full_name: Text
    line1: Text
    line2: OptionalText | None = None
    city: Text
    region: OptionalText | None = None
    postal_code: PostalCode
    country_code: str = Field(description="ISO 3166-1 alpha-2, e.g. US.")

    @field_validator("country_code", mode="before")
    @classmethod
    def _known_country(cls, value: Any) -> Any:
        code = value.strip().upper() if isinstance(value, str) else value
        if code not in COUNTRY_CODES:
            raise ValueError("country_code must be an ISO 3166-1 alpha-2 code")
        return code


class PlaceOrderRequest(Model):
    shipping_address: ShippingAddress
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
    shipping_address: ShippingAddress
    tracking_number: str | None = Field(description="Simulated tracking number, once paid.")
    payment_outcome: PaymentOutcomeValue | None = Field(
        description="Outcome of the last simulated payment attempt."
    )
