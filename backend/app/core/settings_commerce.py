"""Cart, checkout and shipping settings (SHOP-036, SHOP-037). Amounts are integer USD cents."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings

from app.core.settings_limits import LimitSettings


class CommerceSettings(LimitSettings, BaseSettings):
    # FR-CART-002: most units of one product a customer may hold in a cart.
    cart_max_quantity_per_item: int = Field(default=10, ge=1, le=100)
    # Most products one customer may keep on the wishlist.
    wishlist_max_items: int = Field(default=100, ge=1, le=1000)
    # FR-CHK-005: shipping charges in USD cents. Standard shipping is free from the threshold.
    shipping_standard_cents: int = Field(default=599, ge=0, le=100_000)
    shipping_express_cents: int = Field(default=1499, ge=0, le=100_000)
    free_shipping_threshold_cents: int = Field(default=5000, ge=0, le=100_000_000)
