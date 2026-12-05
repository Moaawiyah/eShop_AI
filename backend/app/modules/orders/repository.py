"""Order queries (ADR-0011): bound parameters only; the caller owns the transaction."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.models import Order, OrderItem, OrderStatusEvent


def _lock_id(user_id: int, key: str) -> int:
    """A signed 64-bit advisory-lock ID derived from the customer and the idempotency key."""
    digest = hashlib.sha256(f"order-key|{user_id}|{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


class OrdersRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_idempotency_key(self, user_id: int, key: str) -> None:
        """Serialize concurrent submissions of the same key until the transaction ends, so the
        second one finds the first one's order instead of racing it (AC-016)."""
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(:id)"), {"id": _lock_id(user_id, key)}
        )

    async def by_key(self, user_id: int, key: str) -> Order | None:
        query = select(Order).where(Order.user_id == user_id, Order.idempotency_key == key)
        return (await self._session.scalars(query)).one_or_none()

    async def by_number(
        self, user_id: int, order_number: str, *, lock: bool = False
    ) -> Order | None:
        """The customer's own order; unknown and foreign numbers both give None (AC-018)."""
        query = select(Order).where(Order.user_id == user_id, Order.order_number == order_number)
        if lock:
            query = query.with_for_update()
        return (await self._session.scalars(query)).one_or_none()

    async def page(self, user_id: int, limit: int, offset: int) -> tuple[list[Order], int]:
        """One page of the customer's orders, newest first, and their total count."""
        total = (
            await self._session.execute(
                select(func.count()).select_from(Order).where(Order.user_id == user_id)
            )
        ).scalar_one()
        query = (
            select(Order)
            .where(Order.user_id == user_id)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self._session.scalars(query)).all()), total

    async def events(self, order_id: int) -> list[OrderStatusEvent]:
        query = (
            select(OrderStatusEvent)
            .where(OrderStatusEvent.order_id == order_id)
            .order_by(OrderStatusEvent.id)
        )
        return list((await self._session.scalars(query)).all())

    async def add(self, order: Order, items: Sequence[OrderItem]) -> None:
        self._session.add(order)
        await self._session.flush()
        for item in items:
            item.order_id = order.id
        self._session.add_all(items)
        await self._session.flush()

    def add_event(self, order_id: int, status: str, note: str) -> None:
        self._session.add(OrderStatusEvent(order_id=order_id, status=status, note=note))

    async def items(self, order_ids: Iterable[int]) -> dict[int, list[OrderItem]]:
        ids = sorted(set(order_ids))
        grouped: dict[int, list[OrderItem]] = {i: [] for i in ids}
        if ids:
            rows = await self._session.scalars(
                select(OrderItem).where(OrderItem.order_id.in_(ids)).order_by(OrderItem.id)
            )
            for item in rows:
                grouped[item.order_id].append(item)
        return grouped
