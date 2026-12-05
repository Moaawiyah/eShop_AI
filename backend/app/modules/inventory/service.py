"""Inventory public service (ARCHITECTURE 3.4). Callers own the transaction."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.domain import Availability, availability_of
from app.modules.inventory.models import InventoryItem


class InventoryService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def availability_for(self, product_ids: Iterable[int]) -> dict[int, Availability]:
        """Availability per product; products without stock rows are out of stock."""
        ids = sorted(set(product_ids))
        result: dict[int, Availability] = dict.fromkeys(ids, Availability.OUT_OF_STOCK)
        if not ids:
            return result
        rows = await self._session.execute(
            select(
                InventoryItem.product_id, InventoryItem.on_hand, InventoryItem.low_stock_threshold
            ).where(InventoryItem.product_id.in_(ids))
        )
        for product_id, on_hand, threshold in rows:
            result[product_id] = availability_of(on_hand, threshold)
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
