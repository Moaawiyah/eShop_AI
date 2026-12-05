"""Order history, detail and customer cancellation (FR-ORD-004 to 006).

Every method takes the signed-in customer's `user_id` and only reads or changes that
customer's orders; another customer's order number is "not found" (AC-018).
"""

from __future__ import annotations

import logging
import math

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shipping import ShippingMethod
from app.modules.inventory import InventoryService
from app.modules.orders import presenters
from app.modules.orders.domain import OrderStatus, transition
from app.modules.orders.errors import OrderNotFoundError
from app.modules.orders.models import Order
from app.modules.orders.repository import OrdersRepository
from app.modules.orders.schemas import OrderDetailResponse, OrderListResponse
from app.modules.orders.tracking import RecordedEvent, build_timeline
from app.modules.payments import PaymentsService

logger = logging.getLogger(__name__)
RESTOCKED_STATUSES = frozenset({OrderStatus.PAID, OrderStatus.PROCESSING})


class OrdersService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = OrdersRepository(session)
        self._payments = PaymentsService(session)
        self._inventory = InventoryService(session)

    async def list_orders(self, user_id: int, page: int, page_size: int) -> OrderListResponse:
        orders, total = await self._repository.page(user_id, page_size, (page - 1) * page_size)
        items = await self._repository.items(o.id for o in orders)
        return presenters.order_list(
            orders,
            items,
            total=total,
            page=page,
            page_size=page_size,
            pages=_pages(total, page_size),
        )

    async def get_order(self, user_id: int, order_number: str) -> OrderDetailResponse:
        order = await self._repository.by_number(user_id, order_number)
        if order is None:
            raise OrderNotFoundError
        return await self._detail(order)

    async def cancel(self, user_id: int, order_number: str) -> OrderDetailResponse:
        """Cancel an order the state machine allows (FR-ORD-006). A paid or processing order
        is restocked with movements, in the same transaction as the status change; the order
        row is locked, so a concurrent second cancellation fails instead of restocking twice."""
        order = await self._repository.by_number(user_id, order_number, lock=True)
        if order is None:
            raise OrderNotFoundError
        previous = OrderStatus(order.status)
        target = transition(previous, OrderStatus.CANCELLED)  # `invalid_transition` otherwise
        if previous in RESTOCKED_STATUSES:
            items = (await self._repository.items([order.id]))[order.id]
            await self._inventory.restock_for_order(
                {i.product_id: i.quantity for i in items}, order.id
            )
        order.status = target.value
        self._repository.add_event(order.id, order.status, "Cancelled by the customer")
        await self._session.commit()
        logger.info(
            "Order cancelled (order_number=%s previous_status=%s)",
            order.order_number,
            previous.value,
        )
        return await self._detail(order)

    async def _detail(self, order: Order) -> OrderDetailResponse:
        items = (await self._repository.items([order.id]))[order.id]
        events = [
            RecordedEvent(OrderStatus(e.status), e.note, e.occurred_at)
            for e in await self._repository.events(order.id)
        ]
        timeline = build_timeline(
            events, OrderStatus(order.status), ShippingMethod(order.shipping_method)
        )
        outcome = (await self._payments.latest_outcomes([order.id])).get(order.id)
        return presenters.order_detail(order, items, outcome, timeline)


def _pages(total: int, page_size: int) -> int:
    return max(1, math.ceil(total / page_size)) if total else 0
