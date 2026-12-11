"""Sales analytics trends (SHOP-050, FR-ADM-013): statuses, buckets, comparison, endpoint."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.analytics_support import (
    TODAY,
    analytics,
    at,
    day_offset,
    insert_order,
    products,
)

pytestmark = pytest.mark.anyio
ITEM = (1, "S-1", "P1", 1000, 1)  # an order of 1100 cents with shipping


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """The API tests need Redis for sessions."""


async def test_an_empty_database_gives_zero_filled_buckets_and_empty_lists(
    session: AsyncSession,
) -> None:
    result = await analytics(session, "30d", compare=True)
    assert (result.revenue_cents, result.order_count) == (0, 0)
    assert len(result.trend) == 30
    assert result.trend[0].bucket_start == day_offset(29)
    assert result.trend[-1].bucket_start == TODAY
    assert all((p.revenue_cents, p.order_count) == (0, 0) for p in result.trend)
    assert result.top_products.by_revenue == result.top_products.by_units == []
    assert result.categories == []
    assert result.comparison is not None
    assert result.comparison.revenue_change_pct is None


async def test_only_revenue_statuses_count(session: AsyncSession, clean_tables: Engine) -> None:
    await products(session, 1)
    for status in (
        "paid",
        "processing",
        "shipped",
        "delivered",
        "pending_payment",
        "payment_failed",
        "cancelled",
        "refunded",
    ):
        insert_order(clean_tables, status, at(TODAY), [ITEM])
    result = await analytics(session, "7d")
    assert (result.revenue_cents, result.order_count) == (4400, 4)
    assert (result.trend[-1].revenue_cents, result.trend[-1].order_count) == (4400, 4)
    assert [(p.units, p.revenue_cents) for p in result.top_products.by_units] == [(4, 4000)]


async def test_day_buckets_use_half_open_utc_boundaries(
    session: AsyncSession, clean_tables: Engine
) -> None:
    await products(session, 1)
    first, last = day_offset(2), TODAY
    insert_order(clean_tables, "paid", at(day_offset(3), 23, 59), [ITEM])  # before: out
    insert_order(clean_tables, "paid", datetime(2026, 12, 8, 0, 0, tzinfo=UTC), [ITEM])
    insert_order(clean_tables, "paid", datetime(2026, 12, 8, 23, 59, 59, tzinfo=UTC), [ITEM])
    insert_order(clean_tables, "paid", datetime(2026, 12, 10, 23, 59, 59, tzinfo=UTC), [ITEM])
    insert_order(clean_tables, "paid", datetime(2026, 12, 11, 0, 0, tzinfo=UTC), [ITEM])  # after
    result = await analytics(session, None, first, last)
    assert [(p.bucket_start, p.order_count) for p in result.trend] == [
        (date(2026, 12, 8), 2),
        (date(2026, 12, 9), 0),
        (date(2026, 12, 10), 1),
    ]
    assert result.revenue_cents == 3300


async def test_week_buckets_start_on_monday_with_partial_edges(
    session: AsyncSession, clean_tables: Engine
) -> None:
    await products(session, 1)
    insert_order(clean_tables, "paid", datetime(2026, 12, 6, 23, 59, 59, tzinfo=UTC), [ITEM])
    insert_order(clean_tables, "paid", datetime(2026, 12, 7, 0, 0, tzinfo=UTC), [ITEM])
    insert_order(clean_tables, "paid", datetime(2026, 11, 29, 12, 0, tzinfo=UTC), [ITEM])  # before
    result = await analytics(session, None, date(2026, 12, 3), TODAY, granularity="week")
    assert result.granularity == "week"
    assert [(p.bucket_start, p.order_count) for p in result.trend] == [
        (date(2026, 11, 30), 1),
        (date(2026, 12, 7), 1),
    ]


async def test_a_long_range_is_bucketed_by_week_automatically(session: AsyncSession) -> None:
    result = await analytics(session, "365d")
    assert result.granularity == "week"
    assert 52 <= len(result.trend) <= 54
    assert all(p.bucket_start.weekday() == 0 for p in result.trend)


async def test_comparison_uses_the_previous_equal_length_period(
    session: AsyncSession, clean_tables: Engine
) -> None:
    await products(session, 1)
    insert_order(clean_tables, "paid", at(day_offset(1)), [ITEM, ITEM])  # current: 2200, 1
    insert_order(clean_tables, "paid", at(day_offset(9)), [ITEM])  # previous 7d: 1100, 1
    insert_order(clean_tables, "paid", at(day_offset(7)), [ITEM])  # previous 7d: boundary day
    insert_order(clean_tables, "cancelled", at(day_offset(8)), [ITEM])  # excluded status
    insert_order(clean_tables, "paid", at(day_offset(14)), [ITEM])  # older than previous: out
    result = await analytics(session, "7d", compare=True)
    comparison = result.comparison
    assert comparison is not None
    assert (comparison.start, comparison.end) == (day_offset(13), day_offset(7))
    assert (comparison.revenue_cents, comparison.order_count) == (2200, 2)
    assert (result.revenue_cents, result.order_count) == (2100, 1)
    assert comparison.revenue_change_pct == -4.5
    assert comparison.order_count_change_pct == -50.0


async def test_a_zero_previous_period_has_no_percentage(
    session: AsyncSession, clean_tables: Engine
) -> None:
    await products(session, 1)
    insert_order(clean_tables, "paid", at(TODAY), [ITEM])
    comparison = (await analytics(session, "7d", compare=True)).comparison
    assert comparison is not None
    assert (comparison.revenue_cents, comparison.revenue_change_pct) == (0, None)
    assert comparison.order_count_change_pct is None
    assert (await analytics(session, "7d")).comparison is None


async def test_the_endpoint_returns_analytics_and_validates_input(
    database_settings: Settings, clean_tables: Engine, session: AsyncSession
) -> None:
    await products(session, 1)
    async with signed_in(database_settings, clean_tables) as (_, admin, _id):
        insert_order(clean_tables, "paid", datetime.now(UTC), [ITEM])
        response = await admin.get(f"{ADMIN}/analytics", params={"compare": "true"})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["window"]["preset"] == "30d"
        assert (body["revenue_cents"], body["order_count"]) == (1100, 1)
        assert body["comparison"]["revenue_change_pct"] is None
        assert body["top_products"]["by_revenue"][0]["sku"] == "S-1"
        today = datetime.now(UTC).date().isoformat()
        custom = await admin.get(f"{ADMIN}/analytics", params={"from": today, "to": today})
        assert custom.json()["window"]["days"] == 1
        for params in (
            {"period": "1y"},
            {"granularity": "month"},
            {"top": "21"},
            {"top": "0"},
            {"from": "2026-12-05", "to": "2026-12-04"},
            {"from": "2026-12-05"},
            {"from": "2024-01-01", "to": "2026-12-04"},
            {"from": "2026-12-01", "to": "2026-12-04", "period": "7d"},
            {"from": "not-a-date", "to": "2026-12-04"},
        ):
            rejected = await admin.get(f"{ADMIN}/analytics", params=params)
            assert rejected.status_code == 422, params


async def test_the_endpoint_needs_the_dashboard_permission(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, role=None) as (_, customer, _id):
        assert (await customer.get(f"{ADMIN}/analytics")).status_code == 403
