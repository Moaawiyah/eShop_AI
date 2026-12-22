"""Inventory public service (ARCHITECTURE 3.4). Callers own the transaction."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.domain import Availability, availability_of
from app.modules.inventory.errors import InsufficientStockError
from app.modules.inventory.models import InventoryItem, InventoryMovement
from app.modules.inventory.queries import AVAILABILITY_VIEW


class InventoryService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def availability_for(self, product_ids: Iterable[int]) -> dict[int, Availability]:
        """Availability per product; products without stock rows are out of stock."""
        ids = sorted(set(product_ids))
        result: dict[int, Availability] = dict.fromkeys(ids, Availability.OUT_OF_STOCK)
        if not ids:
            return result
        view = AVAILABILITY_VIEW.c  # category only: no stock count is read (migration 0023)
        rows = await self._session.execute(
            select(view.product_id, view.availability).where(view.product_id.in_(ids))
        )
        for product_id, category in rows:
            result[product_id] = Availability(category)
        return result

    async def on_hand_for(self, product_ids: Iterable[int]) -> dict[int, int]:
        """Units on hand per product (0 without a stock row). INTERNAL: other modules compare
        it with quantities; it must never be copied into a customer-facing response."""
        ids = sorted(set(product_ids))
        result: dict[int, int] = dict.fromkeys(ids, 0)
        if ids:
            rows = await self._session.execute(
                select(InventoryItem.product_id, InventoryItem.on_hand).where(
                    InventoryItem.product_id.in_(ids)
                )
            )
            for product_id, on_hand in rows:
                result[product_id] = on_hand
        return result

    async def lock_and_check(self, requested: Mapping[int, int]) -> list[int]:
        """Lock the stock rows `FOR UPDATE` in ascending product ID order (no deadlocks) and
        return the IDs whose stock is below the requested quantity (ARCHITECTURE 7.5).

        The locks last until the caller's transaction ends; no counts are returned.
        """
        ids = sorted(requested)
        rows = await self._session.execute(
            select(InventoryItem.product_id, InventoryItem.on_hand)
            .where(InventoryItem.product_id.in_(ids))
            .order_by(InventoryItem.product_id)
            .with_for_update()
        )
        on_hand = dict(rows.all())
        return [pid for pid in ids if on_hand.get(pid, 0) < requested[pid]]

    async def decrement_for_order(self, requested: Mapping[int, int], order_id: int) -> None:
        """Subtract the quantities and record one `sale` movement per product, in the caller's
        transaction. The conditional UPDATE is a second guard behind the locks and the
        `on_hand >= 0` check constraint."""
        for product_id in sorted(requested):
            updated = await self._session.execute(
                update(InventoryItem)
                .where(
                    InventoryItem.product_id == product_id,
                    InventoryItem.on_hand >= requested[product_id],
                )
                .values(
                    on_hand=InventoryItem.on_hand - requested[product_id], updated_at=func.now()
                )
                .returning(InventoryItem.product_id)
            )
            if updated.scalar_one_or_none() is None:
                raise InsufficientStockError
            self._session.add(
                InventoryMovement(
                    product_id=product_id,
                    delta=-requested[product_id],
                    reason="sale",
                    order_id=order_id,
                )
            )
        await self._session.flush()

    async def restock_for_order(self, quantities: Mapping[int, int], order_id: int) -> None:
        """Return the quantities of a cancelled order to stock and record one `cancellation`
        movement per product, in the caller's transaction. Rows are updated in ascending
        product order, like the locks taken at checkout."""
        for product_id in sorted(quantities):
            statement = insert(InventoryItem).values(
                product_id=product_id, on_hand=quantities[product_id]
            )
            await self._session.execute(
                statement.on_conflict_do_update(
                    index_elements=[InventoryItem.product_id],
                    set_={
                        "on_hand": InventoryItem.on_hand + statement.excluded.on_hand,
                        "updated_at": func.now(),
                    },
                )
            )
            self._session.add(
                InventoryMovement(
                    product_id=product_id,
                    delta=quantities[product_id],
                    reason="cancellation",
                    order_id=order_id,
                )
            )
        await self._session.flush()

    async def ensure_stock_row(self, product_id: int) -> None:
        """Give a new product a zero-stock row so the back office lists it and can receive stock
        (an existing row is left unchanged). The caller owns the transaction."""
        await self._session.execute(
            insert(InventoryItem)
            .values(product_id=product_id, on_hand=0)
            .on_conflict_do_nothing(index_elements=[InventoryItem.product_id])
        )

    async def never_stocked(self, product_ids: Iterable[int]) -> set[int]:
        """The products with no units on hand and no recorded movement: a sold-out or manually
        emptied product is not one of them."""
        ids = set(product_ids)
        if not ids:
            return set()
        stocked = await self._session.scalars(
            select(InventoryItem.product_id).where(
                InventoryItem.product_id.in_(ids), InventoryItem.on_hand > 0
            )
        )
        moved = await self._session.scalars(
            select(InventoryMovement.product_id).where(InventoryMovement.product_id.in_(ids))
        )
        return ids - set(stocked) - set(moved)

    async def set_stock(self, product_id: int, on_hand: int, low_stock_threshold: int) -> None:
        """Create or replace a stock level (demo and performance data loading)."""
        availability_of(on_hand, low_stock_threshold)  # validates non-negative values
        statement = insert(InventoryItem).values(
            product_id=product_id, on_hand=on_hand, low_stock_threshold=low_stock_threshold
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[InventoryItem.product_id],
                set_={
                    "on_hand": statement.excluded.on_hand,
                    "low_stock_threshold": statement.excluded.low_stock_threshold,
                },
            )
        )

    async def set_stock_many(self, levels: Sequence[tuple[int, int, int]]) -> None:
        """Create or replace many stock levels: `(product_id, on_hand, low_stock_threshold)`.

        One multi-row statement per call; callers batch (bulk data loading only).
        """
        if not levels:
            return
        for _, on_hand, threshold in levels:
            availability_of(on_hand, threshold)  # validates non-negative values
        statement = insert(InventoryItem).values(
            [{"product_id": p, "on_hand": o, "low_stock_threshold": t} for p, o, t in levels]
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[InventoryItem.product_id],
                set_={
                    "on_hand": statement.excluded.on_hand,
                    "low_stock_threshold": statement.excluded.low_stock_threshold,
                },
            )
        )
