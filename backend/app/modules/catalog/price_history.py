"""Public price history reader for the back office (SHOP-056, FR-IMP-010, AC-025).

Read-only: rows are written by the import writer (and later by price sync) in the same
transaction as the price change. Other modules use `PriceHistoryReader` and the dataclasses
here, never the `PriceHistory` ORM model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import PriceHistory, Product

MAX_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class PriceHistoryFilters:
    product_id: int | None = None
    source: str | None = None  # exact match
    simulated: bool | None = None
    changed_from: datetime | None = None  # inclusive
    changed_to: datetime | None = None  # exclusive


@dataclass(frozen=True, slots=True)
class PriceChange:
    id: int
    product_id: int
    sku: str
    product_name: str
    old_price_cents: int
    new_price_cents: int
    source: str
    simulated: bool
    changed_at: datetime


@dataclass(frozen=True, slots=True)
class PriceChangePage:
    items: list[PriceChange]
    total: int


class PriceHistoryReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(
        self, filters: PriceHistoryFilters, *, limit: int = 25, offset: int = 0
    ) -> PriceChangePage:
        """Newest change first; ties break on the row ID so pages are stable."""
        conditions = []
        if filters.product_id is not None:
            conditions.append(PriceHistory.product_id == filters.product_id)
        if filters.source:
            conditions.append(PriceHistory.source == filters.source)
        if filters.simulated is not None:
            conditions.append(PriceHistory.simulated.is_(filters.simulated))
        if filters.changed_from:
            conditions.append(PriceHistory.changed_at >= filters.changed_from)
        if filters.changed_to:
            conditions.append(PriceHistory.changed_at < filters.changed_to)
        total = await self._session.scalar(
            select(func.count()).select_from(PriceHistory).where(*conditions)
        )
        rows = await self._session.execute(
            select(PriceHistory, Product.sku, Product.name)
            .join(Product, Product.id == PriceHistory.product_id)
            .where(*conditions)
            .order_by(PriceHistory.changed_at.desc(), PriceHistory.id.desc())
            .limit(max(1, min(limit, MAX_PAGE_SIZE)))
            .offset(max(0, offset))
        )
        items = [
            PriceChange(
                id=h.id,
                product_id=h.product_id,
                sku=sku,
                product_name=name,
                old_price_cents=h.old_price_cents,
                new_price_cents=h.new_price_cents,
                source=h.source,
                simulated=h.simulated,
                changed_at=h.changed_at,
            )
            for h, sku, name in rows
        ]
        return PriceChangePage(items, total or 0)
