"""Order administration use case (SHOP-044, FR-ADM-008); the transaction boundary is here.

A status change locks the order, applies it (stock restock on cancel included), records ONE
audit entry and commits, all in a single transaction: any failure before the commit rolls the
order, the stock movements, the event and the audit row back together. Refused transitions
record no audit entry.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security_events import security_event
from app.modules.admin.audit_actions import AuditAction
from app.modules.auth.authorization import Actor
from app.modules.orders.admin_schemas import AdminOrderDetail
from app.modules.orders.admin_service import OrdersAdminService
from app.modules.orders.domain import OrderStatus
from app.modules.orders.errors import InvalidTransition
from app.platform import audit


class OrderAdministration:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._orders = OrdersAdminService(session)

    async def transition(
        self, actor: Actor, order_number: str, target: OrderStatus, note: str | None
    ) -> AdminOrderDetail:
        try:
            change = await self._orders.transition(order_number, target, note)
        except InvalidTransition:
            await self._session.rollback()  # releases the row lock; nothing was audited
            security_event(
                "order_transition_refused",
                actor_id=actor.user_id,
                order_number=order_number,
                target=target.value,
            )
            raise
        changes: dict[str, dict[str, Any]] = {
            "status": {"before": change.before, "after": change.after}
        }
        if note:
            changes["note"] = {"before": None, "after": note}
        await audit.record(
            self._session,
            audit.AuditActor.user(actor.user_id),
            AuditAction.ORDER_TRANSITION,
            "order",
            order_number,
            changes,
        )
        await self._session.commit()
        security_event(
            "order_transitioned",
            level=logging.INFO,
            actor_id=actor.user_id,
            order_number=order_number,
            status=target.value,
        )
        return await self._orders.detail(order_number)
