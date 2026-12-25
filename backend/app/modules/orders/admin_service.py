"""Back-office order use cases (FR-ADM-008, ARCHITECTURE 3.7).

Reads never change anything. `transition` locks the order row (`FOR UPDATE`), applies the
change through `OrderTransitions` (the same code path as the customer cancellation, restock
included) and does NOT commit: the admin use case records the audit entry and commits, so the
order, the stock movements, the status event and the audit row are one transaction.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shipping import ShippingMethod
from app.modules.orders import presenters
from app.modules.orders.admin_repository import AdminOrdersRepository, OrderFilter
from app.modules.orders.admin_schemas import (
    AdminOrderCustomer,
    AdminOrderDetail,
    AdminOrderListCustomer,
    AdminOrderListResponse,
    AdminOrderSummary,
    PaymentAttemptResponse,
)
from app.modules.orders.domain import TRANSITIONS, OrderStatus
from app.modules.orders.errors import InvalidTransition, OrderNotFoundError
from app.modules.orders.models import Order
from app.modules.orders.repository import OrdersRepository
from app.modules.orders.schemas import OrderPagination
from app.modules.orders.tracking import RecordedEvent, build_timeline
from app.modules.orders.transitions import OrderTransitions
from app.modules.payments import PaymentsService
from app.modules.users import (
    UserAccount,
    UsersService,
    mask_email,
    mask_name,
    normalize_email,
)

ADMIN_TARGETS = frozenset(
    {OrderStatus.PROCESSING, OrderStatus.SHIPPED, OrderStatus.DELIVERED, OrderStatus.CANCELLED}
)
DEFAULT_NOTES = {
    OrderStatus.PROCESSING: "Order is being prepared",
    OrderStatus.SHIPPED: "Shipped (simulated carrier)",
    OrderStatus.DELIVERED: "Delivered (simulated)",
    OrderStatus.CANCELLED: "Cancelled by an administrator",
}
NUMBER_PREFIX = re.compile(r"^[A-Za-z0-9-]{3,13}$")


@dataclass(frozen=True, slots=True)
class OrderChange:
    order_number: str
    before: OrderStatus
    after: OrderStatus


def _list_customer(user: UserAccount | None) -> AdminOrderListCustomer | None:
    if user is None:
        return None
    return AdminOrderListCustomer(
        id=user.id,
        masked_email=mask_email(user.email),
        masked_name=mask_name(user.display_name),
    )


def _customer(user: UserAccount | None) -> AdminOrderCustomer | None:
    if user is None:
        return None
    return AdminOrderCustomer(id=user.id, email=user.email, display_name=user.display_name)


class OrdersAdminService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._orders = OrdersRepository(session)
        self._admin = AdminOrdersRepository(session)
        self._transitions = OrderTransitions(session, self._orders)
        self._users = UsersService(session)
        self._payments = PaymentsService(session)

    async def search(
        self, q: str | None, flt: OrderFilter, page: int, page_size: int
    ) -> AdminOrderListResponse:
        """`q` is an order number (exact or prefix, 3 to 13 characters) or an exact customer
        email; anything else matches nothing. Status and date filters combine with it."""
        narrowed = await self._with_query(q, flt)
        orders, total = (
            await self._admin.page(narrowed, page_size, (page - 1) * page_size)
            if narrowed is not None
            else ([], 0)
        )
        users = await self._users.get_many({o.user_id for o in orders})
        items = await self._orders.items(o.id for o in orders)
        summaries = [
            AdminOrderSummary(
                order_number=o.order_number,
                status=o.status,  # type: ignore[arg-type]  # constrained by a CHECK constraint
                created_at=o.created_at,
                total_cents=o.total_cents,
                item_count=sum(i.quantity for i in items[o.id]),
                tracking_number=o.tracking_number,
                customer=_list_customer(users.get(o.user_id)),
            )
            for o in orders
        ]
        return AdminOrderListResponse(
            items=summaries,
            pagination=OrderPagination(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=math.ceil(total / page_size),
            ),
        )

    async def _with_query(self, q: str | None, flt: OrderFilter) -> OrderFilter | None:
        """The filter narrowed by `q`; None when `q` cannot match any order."""
        text = (q or "").strip()
        if not text:
            return flt
        if "@" in text:
            try:
                user = await self._users.get_by_email(normalize_email(text))
            except ValueError:
                return None
            return None if user is None else replace(flt, user_id=user.id)
        if NUMBER_PREFIX.fullmatch(text):
            return replace(flt, order_number_prefix=text.upper())
        return None

    async def detail(self, order_number: str) -> AdminOrderDetail:
        order = await self._admin.by_number(order_number)
        if order is None:
            raise OrderNotFoundError
        return await self._detail(order)

    async def transition(
        self, order_number: str, target: OrderStatus, note: str | None
    ) -> OrderChange:
        """Lock the order and move it to `target`; the caller audits and commits. A target the
        back office may not set, or one the state machine refuses, is `invalid_transition`."""
        order = await self._admin.by_number(order_number, lock=True)
        if order is None:
            raise OrderNotFoundError
        if target not in ADMIN_TARGETS:
            raise InvalidTransition
        text = DEFAULT_NOTES[target] + (f". {note}" if note else "")
        before = await self._transitions.apply(order, target, text)
        return OrderChange(order.order_number, before, target)

    async def customer_stats(self, user_ids: list[int]) -> dict[int, tuple[int, int]]:
        """`{user_id: (orders placed, total spent in cents)}` for the customer detail."""
        return await self._admin.stats(user_ids)

    async def _detail(self, order: Order) -> AdminOrderDetail:
        status = OrderStatus(order.status)
        items = (await self._orders.items([order.id]))[order.id]
        events = [
            RecordedEvent(OrderStatus(e.status), e.note, e.occurred_at)
            for e in await self._orders.events(order.id)
        ]
        timeline = build_timeline(events, status, ShippingMethod(order.shipping_method))
        base = presenters.order_detail(order, items, None, timeline)
        attempts = await self._payments.attempts(order.id)
        return AdminOrderDetail(
            **base.model_dump(exclude={"payment_outcome", "cancellable"}),
            customer=_customer(await self._users.get_by_id(order.user_id)),
            payments=[
                PaymentAttemptResponse(
                    outcome=a.outcome.value,
                    amount_cents=a.amount_cents,
                    reference=a.reference,
                    created_at=a.created_at,
                )
                for a in attempts
            ],
            allowed_transitions=sorted(TRANSITIONS[status] & ADMIN_TARGETS),  # type: ignore[arg-type]
        )
