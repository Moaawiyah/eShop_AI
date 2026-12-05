"""Order timeline and simulated tracking projection (FR-ORD-005).

Recorded status events are facts (`occurred=True`). For an order that is paid but not yet
delivered the remaining shipping steps are PROJECTED with deterministic estimated times
derived from the paid time and the shipping method (`simulated=True, occurred=False`). The
projection is display-only: it never changes the order status, which only an administrator
(M4) can advance.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.shipping import ShippingMethod
from app.modules.orders.domain import OrderStatus

LABELS = {
    OrderStatus.PENDING_PAYMENT: "Order placed",
    OrderStatus.PAID: "Payment approved",
    OrderStatus.PAYMENT_FAILED: "Payment failed",
    OrderStatus.PROCESSING: "Preparing shipment",
    OrderStatus.SHIPPED: "Shipped",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Cancelled",
    OrderStatus.REFUNDED: "Refunded",
}
OUT_FOR_DELIVERY = "out_for_delivery"
# (code, label, hours after payment) for standard and express shipping.
PROJECTED_STEPS = (
    (OrderStatus.PROCESSING.value, "Preparing shipment", {"standard": 24, "express": 12}),
    (OrderStatus.SHIPPED.value, "Shipped", {"standard": 48, "express": 24}),
    (OUT_FOR_DELIVERY, "Out for delivery", {"standard": 120, "express": 48}),
    (OrderStatus.DELIVERED.value, "Delivered", {"standard": 144, "express": 60}),
)
PROJECTABLE = frozenset({OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.SHIPPED})


@dataclass(frozen=True, slots=True)
class RecordedEvent:
    status: OrderStatus
    note: str | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class TimelineItem:
    code: str
    label: str
    at: datetime
    occurred: bool
    simulated: bool
    note: str | None = None


def build_timeline(
    events: Sequence[RecordedEvent], status: OrderStatus, method: ShippingMethod
) -> list[TimelineItem]:
    """Recorded events in order, then the projected remaining steps (never changes status)."""
    items = [
        TimelineItem(e.status.value, LABELS[e.status], e.occurred_at, True, False, e.note)
        for e in sorted(events, key=lambda event: event.occurred_at)
    ]
    paid_at = next((e.occurred_at for e in events if e.status is OrderStatus.PAID), None)
    if status in PROJECTABLE and paid_at is not None:
        recorded = {e.status.value for e in events}
        items += [
            TimelineItem(code, label, paid_at + timedelta(hours=hours[method.value]), False, True)
            for code, label, hours in PROJECTED_STEPS
            if code not in recorded
        ]
    return items
