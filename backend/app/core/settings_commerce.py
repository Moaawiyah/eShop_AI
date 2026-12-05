"""Cart, checkout and shipping settings (SHOP-036). Amounts are integer USD cents."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings

from app.core.settings_limits import LimitSettings


class CommerceSettings(LimitSettings, BaseSettings):
    # FR-CART-002: most units of one product a customer may hold in a cart.
    cart_max_quantity_per_item: int = Field(default=10, ge=1, le=100)
