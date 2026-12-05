"""Shipping methods and rates (FR-CHK-005, FR-CHK-006): one rule for the cart quote and checkout.

Amounts are integer USD cents. Standard shipping is free from the threshold; express is never
free. No tax is calculated.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ShippingMethod(StrEnum):
    STANDARD = "standard"
    EXPRESS = "express"


@dataclass(frozen=True, slots=True)
class ShippingRates:
    standard_cents: int
    express_cents: int
    free_threshold_cents: int

    def cost_cents(self, method: ShippingMethod, subtotal_cents: int) -> int:
        if method is ShippingMethod.EXPRESS:
            return self.express_cents
        return 0 if subtotal_cents >= self.free_threshold_cents else self.standard_cents
