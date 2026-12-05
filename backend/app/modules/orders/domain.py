"""Order rules without framework or database code: state machine, shipping, identifiers.

State machine (FR-ORD-001, FR-ORD-002, AC-017); `payment_failed`, `cancelled` and
`refunded` are terminal:

    pending_payment -> paid | payment_failed | cancelled
    paid            -> processing | cancelled | refunded
    processing      -> shipped | cancelled
    shipped         -> delivered
    delivered       -> refunded
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.modules.orders.errors import InvalidTransition


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    PAID = "paid"
    PAYMENT_FAILED = "payment_failed"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING_PAYMENT: frozenset(
        {OrderStatus.PAID, OrderStatus.PAYMENT_FAILED, OrderStatus.CANCELLED}
    ),
    OrderStatus.PAID: frozenset(
        {OrderStatus.PROCESSING, OrderStatus.CANCELLED, OrderStatus.REFUNDED}
    ),
    OrderStatus.PROCESSING: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELLED}),
    OrderStatus.SHIPPED: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset({OrderStatus.REFUNDED}),
    OrderStatus.PAYMENT_FAILED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REFUNDED: frozenset(),
}


def transition(current: OrderStatus, target: OrderStatus) -> OrderStatus:
    """The new status, or `InvalidTransition` when the table does not allow it."""
    if target not in TRANSITIONS[current]:
        raise InvalidTransition
    return target


class ShippingMethod(StrEnum):
    STANDARD = "standard"
    EXPRESS = "express"


@dataclass(frozen=True, slots=True)
class ShippingRates:
    standard_cents: int
    express_cents: int
    free_threshold_cents: int

    def cost_cents(self, method: ShippingMethod, subtotal_cents: int) -> int:
        """Standard shipping is free from the threshold; express is always charged
        (FR-CHK-005). No tax is calculated (FR-CHK-006)."""
        if method is ShippingMethod.EXPRESS:
            return self.express_cents
        return 0 if subtotal_cents >= self.free_threshold_cents else self.standard_cents


CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ORDER_NUMBER_PATTERN = r"^ES-[0-9A-HJKMNP-TV-Z]{10}$"


def new_order_number() -> str:
    """Random, non-sequential and unguessable: `ES-` plus 10 Crockford base32 characters."""
    return "ES-" + "".join(secrets.choice(CROCKFORD) for _ in range(10))


def simulated_tracking_number(order_number: str) -> str:
    """Deterministic fake tracking number (FR-ORD-005); no carrier exists."""
    digest = hashlib.sha256(f"tracking|{order_number}".encode()).hexdigest()
    return f"SIM{int(digest[:15], 16) % 10**12:012d}"


def request_hash(body: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON of a validated request body (idempotency, AC-016)."""
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()
