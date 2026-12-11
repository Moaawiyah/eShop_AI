"""Applying an order status change (FR-ORD-002, FR-ORD-006, FR-ADM-008).

The single place that turns a transition into row changes, used by the customer cancellation
and by the back-office use cases, so the state table (`domain.transition`) and the restock
rule exist once. The caller locks the order row first, owns the transaction and commits
(together with its audit entry, for back-office changes).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory import InventoryService
from app.modules.orders.domain import OrderStatus, simulated_tracking_number, transition
from app.modules.orders.models import Order
from app.modules.orders.repository import OrdersRepository

# Stock was taken at payment and is still reserved to the order in these states.
RESTOCKED_STATUSES = frozenset({OrderStatus.PAID, OrderStatus.PROCESSING})


class OrderTransitions:
    def __init__(self, session: AsyncSession, repository: OrdersRepository) -> None:
        self._repository = repository
        self._inventory = InventoryService(session)

    async def apply(self, order: Order, target: OrderStatus, note: str) -> OrderStatus:
        """Move a LOCKED order to `target`; returns the previous status.

        Raises `InvalidTransition` (409) when the state machine refuses. Cancelling a paid or
        processing order restocks it with movements; shipping assigns the deterministic
        simulated tracking number when the order has none."""
        previous = OrderStatus(order.status)
        new = transition(previous, target)
        if new is OrderStatus.CANCELLED and previous in RESTOCKED_STATUSES:
            items = (await self._repository.items([order.id]))[order.id]
            await self._inventory.restock_for_order(
                {i.product_id: i.quantity for i in items}, order.id
            )
        if new is OrderStatus.SHIPPED and order.tracking_number is None:
            order.tracking_number = simulated_tracking_number(order.order_number)
        order.status = new.value
        self._repository.add_event(order.id, new.value, note)
        return previous
