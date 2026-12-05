"""Timeline and simulated tracking projection (SHOP-038, FR-ORD-005)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.shipping import ShippingMethod
from app.modules.orders.domain import OrderStatus
from app.modules.orders.tracking import RecordedEvent, build_timeline

PLACED = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
PAID_AT = PLACED + timedelta(seconds=1)


def events(*statuses: OrderStatus) -> list[RecordedEvent]:
    times = {s: PLACED + timedelta(seconds=i) for i, s in enumerate(statuses)}
    return [RecordedEvent(s, None, times[s]) for s in statuses]


PAID = events(OrderStatus.PENDING_PAYMENT, OrderStatus.PAID)


def test_a_paid_order_projects_the_remaining_steps_for_standard_shipping() -> None:
    timeline = build_timeline(PAID, OrderStatus.PAID, ShippingMethod.STANDARD)
    assert [(t.code, t.occurred, t.simulated) for t in timeline] == [
        ("pending_payment", True, False),
        ("paid", True, False),
        ("processing", False, True),
        ("shipped", False, True),
        ("out_for_delivery", False, True),
        ("delivered", False, True),
    ]
    projected = [t for t in timeline if t.simulated]
    assert [t.at for t in projected] == [PAID_AT + timedelta(hours=h) for h in (24, 48, 120, 144)]
    assert [t.label for t in projected] == [
        "Preparing shipment",
        "Shipped",
        "Out for delivery",
        "Delivered",
    ]


def test_express_shipping_projects_earlier_dates() -> None:
    timeline = build_timeline(PAID, OrderStatus.PAID, ShippingMethod.EXPRESS)
    assert [t.at for t in timeline if t.simulated] == [
        PAID_AT + timedelta(hours=h) for h in (12, 24, 48, 60)
    ]


def test_projection_is_deterministic() -> None:
    first = build_timeline(PAID, OrderStatus.PAID, ShippingMethod.STANDARD)
    assert first == build_timeline(PAID, OrderStatus.PAID, ShippingMethod.STANDARD)


def test_recorded_steps_are_not_projected_again() -> None:
    shipped = events(
        OrderStatus.PENDING_PAYMENT, OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.SHIPPED
    )
    timeline = build_timeline(shipped, OrderStatus.SHIPPED, ShippingMethod.STANDARD)
    assert [t.code for t in timeline if t.simulated] == ["out_for_delivery", "delivered"]
    assert all(t.occurred for t in timeline if not t.simulated)


@pytest.mark.parametrize(
    "status",
    [
        OrderStatus.PENDING_PAYMENT,
        OrderStatus.PAYMENT_FAILED,
        OrderStatus.CANCELLED,
        OrderStatus.DELIVERED,
        OrderStatus.REFUNDED,
    ],
)
def test_nothing_is_projected_outside_the_shipping_phase(status: OrderStatus) -> None:
    timeline = build_timeline(PAID, status, ShippingMethod.STANDARD)
    assert not [t for t in timeline if t.simulated]


def test_an_order_that_was_never_paid_has_no_projection() -> None:
    placed = events(OrderStatus.PENDING_PAYMENT)
    assert not [
        t for t in build_timeline(placed, OrderStatus.PAID, ShippingMethod.STANDARD) if t.simulated
    ]
