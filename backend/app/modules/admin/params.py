"""Shared query-parameter helpers for admin routes."""

from __future__ import annotations

from datetime import UTC, datetime

from app.modules.admin.errors import InvalidTimeRangeError


def to_utc(value: datetime | None) -> datetime | None:
    """A naive value is read as UTC; an aware one is converted to UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utc_range(
    start: datetime | None, end: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Both bounds in UTC; `InvalidTimeRangeError` (422) when `start` is after `end`."""
    first, last = to_utc(start), to_utc(end)
    if first is not None and last is not None and first > last:
        raise InvalidTimeRangeError
    return first, last
