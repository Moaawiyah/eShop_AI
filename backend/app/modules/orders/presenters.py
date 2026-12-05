"""Map order rows to API models."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.core.addresses import PostalAddress
from app.modules.orders.domain import TRANSITIONS, OrderStatus
from app.modules.orders.models import Order, OrderItem
from app.modules.orders.schemas import (
    OrderDetailResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderPagination,
    OrderResponse,
    OrderSummary,
    TimelineEntry,
)
from app.modules.orders.tracking import TimelineItem
from app.modules.payments import PaymentOutcome


def order_response(
    order: Order, items: Sequence[OrderItem], outcome: PaymentOutcome | None
) -> OrderResponse:
    return OrderResponse(
        order_number=order.order_number,
        status=order.status,  # type: ignore[arg-type]  # constrained by a CHECK constraint
        created_at=order.created_at,
        items=[
            OrderItemResponse(
                sku=item.sku,
                product_name=item.product_name,
                unit_price_cents=item.unit_price_cents,
                quantity=item.quantity,
                line_total_cents=item.line_total_cents,
            )
            for item in items
        ],
        subtotal_cents=order.subtotal_cents,
        shipping_cents=order.shipping_cents,
        total_cents=order.total_cents,
        shipping_method=order.shipping_method,  # type: ignore[arg-type]  # CHECK constraint
        shipping_address=PostalAddress.model_validate(order.shipping_address),
        tracking_number=order.tracking_number,
        payment_outcome=outcome.value if outcome else None,
    )


def order_detail(
    order: Order,
    items: Sequence[OrderItem],
    outcome: PaymentOutcome | None,
    timeline: Sequence[TimelineItem],
) -> OrderDetailResponse:
    base = order_response(order, items, outcome)
    return OrderDetailResponse(
        **base.model_dump(),
        timeline=[
            TimelineEntry(
                code=t.code,
                label=t.label,
                at=t.at,
                occurred=t.occurred,
                simulated=t.simulated,
                note=t.note,
            )
            for t in timeline
        ],
        cancellable=OrderStatus.CANCELLED in TRANSITIONS[OrderStatus(order.status)],
    )


def order_list(
    orders: Sequence[Order],
    items: Mapping[int, Sequence[OrderItem]],
    *,
    total: int,
    page: int,
    page_size: int,
    pages: int,
) -> OrderListResponse:
    return OrderListResponse(
        items=[
            OrderSummary(
                order_number=o.order_number,
                status=o.status,  # type: ignore[arg-type]  # constrained by a CHECK constraint
                created_at=o.created_at,
                total_cents=o.total_cents,
                item_count=sum(i.quantity for i in items[o.id]),
                tracking_number=o.tracking_number,
            )
            for o in orders
        ],
        pagination=OrderPagination(
            page=page, page_size=page_size, total_items=total, total_pages=pages
        ),
    )
