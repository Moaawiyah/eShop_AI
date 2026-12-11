"""Order KPIs for the back-office dashboard (FR-ADM-012); definitions in ARCHITECTURE 8.1.

Revenue orders are `paid`, `processing`, `shipped` and `delivered`. Every other status is
excluded and only counted, so the treatment is visible. All aggregation runs in the database
and is bounded by the period; `created_at` is measured in UTC.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.domain import OrderStatus
from app.modules.orders.models import Order

REVENUE_STATUSES = (
    OrderStatus.PAID,
    OrderStatus.PROCESSING,
    OrderStatus.SHIPPED,
    OrderStatus.DELIVERED,
)
EXCLUDED_STATUSES = tuple(s for s in OrderStatus if s not in REVENUE_STATUSES)
MAX_SERIES_DAYS = 90


@dataclass(frozen=True, slots=True)
class DayPoint:
    day: date
    revenue_cents: int
    order_count: int


@dataclass(frozen=True, slots=True)
class OrderKpis:
    revenue_cents: int
    order_count: int
    excluded: dict[OrderStatus, int]
    daily: list[DayPoint]


def window_start(now: datetime, days: int | None) -> datetime | None:
    """00:00 UTC of the first of `days` calendar days ending today; `None` means all time."""
    if days is None:
        return None
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days - 1)


async def order_kpis(session: AsyncSession, now: datetime, days: int | None) -> OrderKpis:
    """KPIs of orders created from the window start (inclusive) up to `now` (inclusive)."""
    start = window_start(now, days)
    created = Order.created_at
    in_window = [created <= now] + ([created >= start] if start else [])
    rows = await session.execute(
        select(Order.status, func.count(), func.coalesce(func.sum(Order.total_cents), 0))
        .where(*in_window)
        .group_by(Order.status)
    )
    totals = {OrderStatus(status): (n, int(cents)) for status, n, cents in rows.tuples()}
    revenue = [totals.get(s, (0, 0)) for s in REVENUE_STATUSES]
    series_start = start or now.astimezone(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(days=MAX_SERIES_DAYS - 1)
    day = func.date_trunc("day", func.timezone("UTC", created))
    daily_rows = await session.execute(
        select(day, func.count(), func.sum(Order.total_cents))
        .where(
            Order.status.in_([s.value for s in REVENUE_STATUSES]),
            created >= series_start,
            created <= now,
        )
        .group_by(day)
    )
    by_day = {d.date(): (n, int(cents)) for d, n, cents in daily_rows.tuples()}
    first = series_start.date()
    points = []
    for offset in range((now.astimezone(UTC).date() - first).days + 1):
        current = first + timedelta(days=offset)
        count, cents = by_day.get(current, (0, 0))
        points.append(DayPoint(current, cents, count))
    return OrderKpis(
        revenue_cents=sum(cents for _, cents in revenue),
        order_count=sum(n for n, _ in revenue),
        excluded={s: totals.get(s, (0, 0))[0] for s in EXCLUDED_STATUSES},
        daily=points,
    )
