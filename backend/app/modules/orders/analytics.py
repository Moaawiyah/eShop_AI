"""Revenue trends for the sales analytics page (FR-ADM-013); definitions in ARCHITECTURE 8.2.

Revenue orders are those of `metrics.REVENUE_STATUSES`. Ranges are half-open UTC intervals
`[start, end)` on `orders.created_at`, so adjacent ranges never double count. Everything is
aggregated in PostgreSQL (`ix_orders_status_created_at` serves the filter); rows are never summed
in Python.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.metrics import REVENUE_STATUSES
from app.modules.orders.models import Order

Granularity = Literal["day", "week"]
REVENUE_STATUS_VALUES = [s.value for s in REVENUE_STATUSES]


@dataclass(frozen=True, slots=True)
class Totals:
    revenue_cents: int
    order_count: int


@dataclass(frozen=True, slots=True)
class TrendBucket:
    start: date
    revenue_cents: int
    order_count: int


def revenue_window(start: datetime, end: datetime) -> tuple[ColumnElement[bool], ...]:
    """WHERE conditions: revenue statuses and `start <= created_at < end`."""
    created = Order.created_at
    return (Order.status.in_(REVENUE_STATUS_VALUES), created >= start, created < end)


def trend_statement(start: datetime, end: datetime, granularity: Granularity) -> Select[Any]:
    bucket = func.date_trunc(granularity, func.timezone("UTC", Order.created_at))
    return (
        select(bucket, func.count(), func.sum(Order.total_cents))
        .where(*revenue_window(start, end))
        .group_by(bucket)
    )


def bucket_starts(start: date, end_exclusive: date, granularity: Granularity) -> list[date]:
    """Every bucket start from the one containing `start` up to the day before `end_exclusive`."""
    first = start - timedelta(days=start.weekday()) if granularity == "week" else start
    step = timedelta(days=7 if granularity == "week" else 1)
    starts = []
    while first < end_exclusive:
        starts.append(first)
        first += step
    return starts


async def revenue_trend(
    session: AsyncSession, start: datetime, end: datetime, granularity: Granularity
) -> list[TrendBucket]:
    """Zero-filled buckets; weeks start on Monday and the first or last may be partial."""
    rows = await session.execute(trend_statement(start, end, granularity))
    found = {bucket.date(): (n, int(cents)) for bucket, n, cents in rows}
    return [
        TrendBucket(day, found.get(day, (0, 0))[1], found.get(day, (0, 0))[0])
        for day in bucket_starts(start.date(), end.date(), granularity)
    ]


async def revenue_totals(session: AsyncSession, start: datetime, end: datetime) -> Totals:
    row = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Order.total_cents), 0)).where(
                *revenue_window(start, end)
            )
        )
    ).one()
    return Totals(revenue_cents=int(row[1]), order_count=int(row[0]))
