"""Sales analytics (FR-ADM-013): range rules and composition of the orders public queries."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.analytics_schemas import (
    AnalyticsPreset,
    AnalyticsResponse,
    AnalyticsWindow,
    CategoryPerformance,
    Comparison,
    Granularity,
    GranularityChoice,
    TopProduct,
    TopProducts,
    TrendPoint,
)
from app.modules.admin.errors import InvalidAnalyticsRangeError
from app.modules.orders.analytics import Totals, revenue_totals, revenue_trend
from app.modules.orders.analytics_sales import ProductSales, category_performance, top_products

PRESET_DAYS: dict[AnalyticsPreset, int] = {"7d": 7, "30d": 30, "90d": 90, "365d": 365}
MAX_SPAN_DAYS = 366
AUTO_DAILY_MAX_DAYS = 90


def resolve_window(
    preset: AnalyticsPreset | None, start: date | None, end: date | None, today: date
) -> AnalyticsWindow:
    """A preset (`Nd` ends today) or a custom inclusive UTC day range; never after today."""
    if (start is None) != (end is None):
        raise InvalidAnalyticsRangeError("`from` and `to` must be given together.")
    if start is not None and end is not None:
        if preset is not None:
            raise InvalidAnalyticsRangeError("Use either `period` or `from` and `to`.")
        last = min(end, today)  # a range reaching into the future ends today
        if start > last:
            raise InvalidAnalyticsRangeError("`from` must not be after `to` or today.")
        days = (last - start).days + 1
        if days > MAX_SPAN_DAYS:
            raise InvalidAnalyticsRangeError(f"The range must not exceed {MAX_SPAN_DAYS} days.")
        return AnalyticsWindow(preset="custom", start=start, end=last, days=days)
    chosen = preset or "30d"
    days = PRESET_DAYS[chosen]
    return AnalyticsWindow(
        preset=chosen, start=today - timedelta(days=days - 1), end=today, days=days
    )


def pick_granularity(choice: GranularityChoice, days: int) -> Granularity:
    if choice != "auto":
        return choice
    return "day" if days <= AUTO_DAILY_MAX_DAYS else "week"


def change_pct(current: int, previous: int) -> float | None:
    """Percent change to 1 decimal; `None` (undefined) when the previous value is 0."""
    if previous == 0:
        return None
    return round((current - previous) * 1000 / previous) / 10


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _product(row: ProductSales) -> TopProduct:
    return TopProduct(
        product_id=row.product_id,
        sku=row.sku,
        name=row.name,
        units=row.units,
        revenue_cents=row.revenue_cents,
    )


def _comparison(window: AnalyticsWindow, current: Totals, previous: Totals) -> Comparison:
    return Comparison(
        start=window.start - timedelta(days=window.days),
        end=window.start - timedelta(days=1),
        revenue_cents=previous.revenue_cents,
        order_count=previous.order_count,
        revenue_change_pct=change_pct(current.revenue_cents, previous.revenue_cents),
        order_count_change_pct=change_pct(current.order_count, previous.order_count),
    )


async def build_analytics(
    session: AsyncSession,
    window: AnalyticsWindow,
    granularity: Granularity,
    *,
    top: int,
    compare: bool,
    now: datetime,
) -> AnalyticsResponse:
    start, end = _midnight(window.start), _midnight(window.end + timedelta(days=1))
    buckets = await revenue_trend(session, start, end, granularity)
    totals = Totals(sum(b.revenue_cents for b in buckets), sum(b.order_count for b in buckets))
    previous = None
    if compare:
        before = start - timedelta(days=window.days)
        previous = _comparison(window, totals, await revenue_totals(session, before, start))
    by_revenue = await top_products(session, start, end, top, "revenue")
    by_units = await top_products(session, start, end, top, "units")
    return AnalyticsResponse(
        window=window,
        granularity=granularity,
        generated_at=now,
        revenue_cents=totals.revenue_cents,
        order_count=totals.order_count,
        trend=[
            TrendPoint(
                bucket_start=b.start, revenue_cents=b.revenue_cents, order_count=b.order_count
            )
            for b in buckets
        ],
        comparison=previous,
        top_products=TopProducts(
            by_revenue=[_product(p) for p in by_revenue],
            by_units=[_product(p) for p in by_units],
        ),
        categories=[
            CategoryPerformance(
                category_id=c.category_id,
                name=c.name,
                revenue_cents=c.revenue_cents,
                units=c.units,
                order_count=c.order_count,
            )
            for c in await category_performance(session, start, end)
        ],
    )
