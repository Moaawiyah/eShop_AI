"""Range, granularity and percentage rules of the sales analytics (SHOP-050)."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.admin.analytics import (
    MAX_SPAN_DAYS,
    change_pct,
    pick_granularity,
    resolve_window,
)
from app.modules.admin.errors import InvalidAnalyticsRangeError
from app.modules.orders.analytics import bucket_starts

TODAY = date(2026, 12, 10)


@pytest.mark.parametrize(("preset", "days"), [("7d", 7), ("30d", 30), ("90d", 90), ("365d", 365)])
def test_presets_end_today_and_cover_n_utc_days(preset: str, days: int) -> None:
    window = resolve_window(preset, None, None, TODAY)  # type: ignore[arg-type]
    assert (window.end, window.days, window.preset) == (TODAY, days, preset)
    assert (window.end - window.start).days == days - 1


def test_the_default_is_thirty_days() -> None:
    assert resolve_window(None, None, None, TODAY).preset == "30d"


def test_a_custom_range_is_inclusive_and_the_future_is_clamped_to_today() -> None:
    window = resolve_window(None, date(2026, 12, 1), date(2026, 12, 3), TODAY)
    assert (window.preset, window.days) == ("custom", 3)
    assert resolve_window(None, date(2026, 12, 9), date(2027, 1, 1), TODAY).end == TODAY
    assert resolve_window(None, TODAY, TODAY, TODAY).days == 1


def test_the_longest_allowed_span_is_366_days() -> None:
    assert resolve_window(None, date(2025, 12, 10), TODAY, TODAY).days == MAX_SPAN_DAYS
    with pytest.raises(InvalidAnalyticsRangeError, match="366"):
        resolve_window(None, date(2025, 12, 9), TODAY, TODAY)


@pytest.mark.parametrize(
    ("preset", "start", "end"),
    [
        (None, date(2026, 12, 5), date(2026, 12, 4)),  # from after to
        (None, date(2026, 12, 11), date(2026, 12, 20)),  # entirely in the future
        (None, date(2026, 12, 1), None),  # incomplete
        (None, None, date(2026, 12, 1)),
        ("7d", date(2026, 12, 1), date(2026, 12, 2)),  # preset and custom together
    ],
)
def test_invalid_custom_ranges_are_rejected(
    preset: str | None, start: date | None, end: date | None
) -> None:
    with pytest.raises(InvalidAnalyticsRangeError):
        resolve_window(preset, start, end, TODAY)  # type: ignore[arg-type]


def test_granularity_is_automatic_or_allow_listed() -> None:
    assert pick_granularity("auto", 90) == "day"
    assert pick_granularity("auto", 91) == "week"
    assert pick_granularity("week", 7) == "week"
    assert pick_granularity("day", 366) == "day"


def test_percent_change_rounds_to_one_decimal_and_is_undefined_for_a_zero_base() -> None:
    assert change_pct(150, 100) == 50.0
    assert change_pct(50, 100) == -50.0
    assert change_pct(1, 3) == -66.7
    assert change_pct(0, 100) == -100.0
    assert change_pct(5, 0) is None
    assert change_pct(0, 0) is None


def test_week_buckets_start_on_monday_and_cover_the_range() -> None:
    days = bucket_starts(date(2026, 12, 9), date(2026, 12, 22), "week")  # Wed .. Mon
    assert days == [date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21)]
    assert len(bucket_starts(date(2026, 12, 1), date(2026, 12, 4), "day")) == 3
