"""Cart and wishlist API models. Prices come from the server only; availability is a
category, never a stock count (AC-010, AC-029). Requests forbid unknown fields."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.cart.models import MAX_QUANTITY_LIMIT

AvailabilityValue = Literal["in_stock", "low_stock", "out_of_stock"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetQuantityRequest(Model):
    """No price field exists: a client-supplied price is rejected as an unknown field."""

    quantity: int = Field(
        strict=True, ge=1, le=MAX_QUANTITY_LIMIT, description="New quantity of the line (>= 1)."
    )


class ProductImage(Model):
    url: str = Field(description="Path relative to the storefront origin.")
    alt_text: str


class CartProduct(Model):
    product_id: int
    slug: str
    name: str
    brand_name: str
    image: ProductImage | None
    availability: AvailabilityValue
    unit_price_cents: int = Field(description="Current price in USD cents.")


class CartNotice(Model):
    code: Literal["price_changed", "availability_changed", "unavailable"]
    message: str
    previous_price_cents: int | None = None
    current_price_cents: int | None = None


class CartLine(Model):
    product: CartProduct
    quantity: int
    line_total_cents: int
    notices: list[CartNotice]


class ShippingOption(Model):
    method: Literal["standard", "express"]
    price_cents: int = Field(description="Shipping charge in USD cents (0 when free).")
    total_cents: int = Field(
        description="Subtotal plus shipping: send it as `expected_total_cents` at checkout."
    )


class CartResponse(Model):
    lines: list[CartLine]
    item_count: int = Field(description="Total units in the cart.")
    subtotal_cents: int = Field(description="Sum of current unit price x quantity, in USD cents.")
    shipping_options: list[ShippingOption] = Field(
        description="Totals per shipping method; empty for an empty cart."
    )


class WishlistEntry(Model):
    product: CartProduct
    added_at: datetime


class WishlistResponse(Model):
    items: list[WishlistEntry]
