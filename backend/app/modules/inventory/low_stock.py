"""Back-office low-stock report (FR-ADM-012): counts and the most urgent active products.

Uses the availability rule (`availability_case`) and counts active products only. A product
without an inventory row is out of stock, as everywhere else. `products` is reached through the
schema-level table reference (the inventory models already declare the foreign key), never by
importing the catalog module. Exact counts are for back-office use only.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base
from app.modules.inventory.domain import DEFAULT_LOW_STOCK_THRESHOLD, Availability
from app.modules.inventory.models import InventoryItem
from app.modules.inventory.queries import availability_case

URGENT_LIMIT_MAX = 20


@dataclass(frozen=True, slots=True)
class UrgentProduct:
    product_id: int
    sku: str
    name: str
    slug: str
    availability: Availability
    on_hand: int
    low_stock_threshold: int


@dataclass(frozen=True, slots=True)
class LowStockReport:
    low_stock_count: int
    out_of_stock_count: int
    urgent: list[UrgentProduct]


async def low_stock_report(session: AsyncSession, limit: int = 5) -> LowStockReport:
    """Counts plus up to `limit` (at most 20) products, out of stock first, then fewest left."""
    products = Base.metadata.tables["products"].c
    item = InventoryItem.__table__.c
    on_hand = func.coalesce(item.on_hand, 0)
    threshold = func.coalesce(item.low_stock_threshold, DEFAULT_LOW_STOCK_THRESHOLD)
    category = availability_case(on_hand, threshold)
    base = (
        select(
            products.id.label("id"),
            products.sku,
            products.name,
            products.slug,
            category.label("category"),
            on_hand.label("on_hand"),
            threshold.label("threshold"),
        )
        .select_from(Base.metadata.tables["products"].outerjoin(item.product_id.table))
        .where(products.status == "active")
        .subquery()
    )
    needs_attention = base.c.category != Availability.IN_STOCK.value
    counts = await session.execute(
        select(base.c.category, func.count()).where(needs_attention).group_by(base.c.category)
    )
    by_category: dict[str, int] = dict(counts.tuples().all())
    rows = await session.execute(
        select(base)
        .where(needs_attention)
        .order_by(base.c.on_hand, base.c.name, base.c.id)
        .limit(max(0, min(limit, URGENT_LIMIT_MAX)))
    )
    return LowStockReport(
        low_stock_count=by_category.get(Availability.LOW_STOCK.value, 0),
        out_of_stock_count=by_category.get(Availability.OUT_OF_STOCK.value, 0),
        urgent=[
            UrgentProduct(
                r.id, r.sku, r.name, r.slug, Availability(r.category), r.on_hand, r.threshold
            )
            for r in rows
        ],
    )
