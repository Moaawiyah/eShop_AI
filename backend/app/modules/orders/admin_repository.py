"""Back-office order queries: filtered, stably ordered and paginated (bound parameters only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.models import Order


@dataclass(frozen=True, slots=True)
class OrderFilter:
    """`order_number_prefix` is upper-case `[A-Z0-9-]`; the range is [created_from, created_to)."""

    status: str | None = None
    order_number_prefix: str | None = None
    user_id: int | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        found: list[ColumnElement[bool]] = []
        if self.status is not None:
            found.append(Order.status == self.status)
        if self.order_number_prefix is not None:
            found.append(Order.order_number.like(self.order_number_prefix + "%"))
        if self.user_id is not None:
            found.append(Order.user_id == self.user_id)
        if self.created_from is not None:
            found.append(Order.created_at >= self.created_from)
        if self.created_to is not None:
            found.append(Order.created_at < self.created_to)
        return found


class AdminOrdersRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(self, flt: OrderFilter, limit: int, offset: int) -> tuple[list[Order], int]:
        """Newest first with the ID as tie-breaker, so pages never overlap or skip."""
        conditions = flt.conditions()
        total = (
            await self._session.execute(select(func.count()).select_from(Order).where(*conditions))
        ).scalar_one()
        query = (
            select(Order)
            .where(*conditions)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self._session.scalars(query)).all()), int(total)

    async def by_number(self, order_number: str, *, lock: bool = False) -> Order | None:
        query = select(Order).where(Order.order_number == order_number)
        if lock:
            query = query.with_for_update()
        return (await self._session.scalars(query)).one_or_none()

    async def stats(self, user_ids: list[int]) -> dict[int, tuple[int, int]]:
        """`{user_id: (order count, total spent in cents)}`; cancelled, failed and refunded
        orders are not counted as spent, and customers without orders are absent."""
        spent = ("paid", "processing", "shipped", "delivered")
        rows = await self._session.execute(
            select(
                Order.user_id,
                func.count(),
                func.coalesce(func.sum(Order.total_cents).filter(Order.status.in_(spent)), 0),
            )
            .where(Order.user_id.in_(user_ids))
            .group_by(Order.user_id)
        )
        return {user_id: (int(n), int(total)) for user_id, n, total in rows}
