"""Map order rows to API models."""

from __future__ import annotations

from collections.abc import Sequence

from app.modules.orders.models import Order, OrderItem
from app.modules.orders.schemas import OrderItemResponse, OrderResponse, ShippingAddress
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
        shipping_address=ShippingAddress.model_validate(order.shipping_address),
        tracking_number=order.tracking_number,
        payment_outcome=outcome.value if outcome else None,
    )
