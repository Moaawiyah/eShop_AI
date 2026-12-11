"""Back-office stock use cases (SHOP-043, FR-ADM-006, FR-ADM-007). Callers own the transaction.

Exact counts leave this module only through here, for the back office. An adjustment locks the
item row `FOR UPDATE` (the lock checkout and cancellation take, ascending product order; one
row here, so the order is trivially the same), so it serializes with them and with other
adjustments.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.domain import (
    MAX_ON_HAND,
    AdjustmentReason,
    Availability,
    availability_of,
    delta_matches_reason,
)
from app.modules.inventory.errors import InvalidAdjustmentError, NegativeStockError, StockLimitError
from app.modules.inventory.models import InventoryItem, InventoryMovement
from app.modules.inventory.queries import availability_rows


@dataclass(frozen=True, slots=True)
class StockLevel:
    product_id: int
    on_hand: int
    low_stock_threshold: int
    availability: Availability
    last_movement_at: datetime | None


@dataclass(frozen=True, slots=True)
class Movement:
    id: int
    product_id: int
    delta: int
    reason: str
    adjustment_reason: str | None
    note: str | None
    actor_id: int | None
    order_id: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MovementFilter:
    product_id: int | None = None
    reason: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        found: list[ColumnElement[bool]] = []
        move = InventoryMovement
        if self.product_id is not None:
            found.append(move.product_id == self.product_id)
        if self.reason is not None:
            found.append((move.reason == self.reason) | (move.adjustment_reason == self.reason))
        if self.created_from is not None:
            found.append(move.created_at >= self.created_from)
        if self.created_to is not None:
            found.append(move.created_at < self.created_to)
        return found


def _movement(row: InventoryMovement) -> Movement:
    return Movement(
        row.id,
        row.product_id,
        row.delta,
        row.reason,
        row.adjustment_reason,
        row.note,
        row.actor_id,
        row.order_id,
        row.created_at,
    )


class StockAdministration:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def overview(
        self,
        *,
        product_ids: Collection[int] | None,
        statuses: Collection[Availability] | None,
        limit: int,
        offset: int,
    ) -> tuple[list[StockLevel], int]:
        """Stock levels by product ID; `product_ids` / `statuses` narrow the result."""
        item = InventoryItem
        derived = availability_rows()
        status = derived.c
        last = (
            select(func.max(InventoryMovement.created_at))
            .where(InventoryMovement.product_id == item.product_id)
            .scalar_subquery()
        )
        base = select(item.product_id).join(derived, status.product_id == item.product_id)
        if product_ids is not None:
            base = base.where(item.product_id.in_(sorted(product_ids)))
        if statuses is not None:
            base = base.where(status.availability.in_([s.value for s in statuses]))
        total = (
            await self._session.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()
        rows = await self._session.execute(
            base.add_columns(item.on_hand, item.low_stock_threshold, status.availability, last)
            .order_by(item.product_id)
            .limit(limit)
            .offset(offset)
        )
        levels = [StockLevel(p, o, t, Availability(a), m) for p, o, t, a, m in rows]
        return levels, total

    async def level(self, product_id: int) -> StockLevel | None:
        levels, _ = await self.overview(product_ids=[product_id], statuses=None, limit=1, offset=0)
        return levels[0] if levels else None

    async def adjust(
        self,
        product_id: int,
        delta: int,
        reason: AdjustmentReason,
        note: str | None,
        actor_id: int,
    ) -> tuple[int, int, Movement]:
        """Apply a signed change under the row lock; returns `(before, after, movement)`.

        Raises `NegativeStockError` rather than going below zero, `StockLimitError` above the
        maximum, `InvalidAdjustmentError` when the sign contradicts the reason code. The
        product must have a stock row (created at zero when the product exists but has none).
        """
        if not delta_matches_reason(reason, delta):
            raise InvalidAdjustmentError
        await self._ensure_row(product_id)
        before = (
            await self._session.execute(
                select(InventoryItem.on_hand)
                .where(InventoryItem.product_id == product_id)
                .with_for_update()
            )
        ).scalar_one()
        after = before + delta
        if after < 0:
            raise NegativeStockError
        if after > MAX_ON_HAND:
            raise StockLimitError
        await self._session.execute(
            update(InventoryItem)
            .where(InventoryItem.product_id == product_id)
            .values(on_hand=after, updated_at=func.now())
        )
        row = InventoryMovement(
            product_id=product_id,
            delta=delta,
            reason="adjustment",
            adjustment_reason=reason.value,
            note=note,
            actor_id=actor_id,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return before, after, _movement(row)

    async def _ensure_row(self, product_id: int) -> None:
        """A product that exists but has no stock row starts at zero (the product must exist)."""
        await self._session.execute(
            insert(InventoryItem)
            .values(product_id=product_id, on_hand=0)
            .on_conflict_do_nothing(index_elements=[InventoryItem.product_id])
        )

    async def set_threshold(self, product_id: int, threshold: int) -> tuple[int, int]:
        """Set the low-stock threshold under the row lock; returns `(before, after)`."""
        availability_of(0, threshold)  # validates non-negative
        await self._ensure_row(product_id)
        before = (
            await self._session.execute(
                select(InventoryItem.low_stock_threshold)
                .where(InventoryItem.product_id == product_id)
                .with_for_update()
            )
        ).scalar_one()
        if before != threshold:
            await self._session.execute(
                update(InventoryItem)
                .where(InventoryItem.product_id == product_id)
                .values(low_stock_threshold=threshold, updated_at=func.now())
            )
        return before, threshold

    async def movements(
        self, filters: MovementFilter, *, limit: int, offset: int
    ) -> tuple[list[Movement], int]:
        """Movement history, newest first."""
        conditions = filters.conditions()
        total = (
            await self._session.execute(
                select(func.count()).select_from(InventoryMovement).where(*conditions)
            )
        ).scalar_one()
        rows = await self._session.execute(
            select(InventoryMovement)
            .where(*conditions)
            .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [_movement(row) for row in rows.scalars()], total
