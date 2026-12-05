"""Pure cart rules and the sign-in merge hook's failure handling (SHOP-036)."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from app.core.shipping import ShippingRates
from app.modules.cart.domain import NoticeCode, line_notices, line_total, merge_cap
from app.modules.cart.hooks import guest_cart_merger

RATES = ShippingRates(standard_cents=599, express_cents=1499, free_threshold_cents=5000)


def notices(**overrides: Any) -> list[NoticeCode]:
    values = {
        "price_when_added": 1000,
        "current_price": 1000,
        "is_active": True,
        "quantity": 2,
        "on_hand": 5,
    }
    return [n.code for n in line_notices(**{**values, **overrides})]


def test_no_notice_when_nothing_changed() -> None:
    assert notices() == []


def test_price_change_carries_both_prices() -> None:
    (notice,) = line_notices(
        price_when_added=1000, current_price=900, is_active=True, quantity=1, on_hand=5
    )
    assert (notice.code, notice.previous_price_cents, notice.current_price_cents) == (
        NoticeCode.PRICE_CHANGED,
        1000,
        900,
    )


def test_inactive_products_only_report_unavailability() -> None:
    assert notices(is_active=False, current_price=1) == [NoticeCode.UNAVAILABLE]


def test_stock_shortfall_and_price_change_combine() -> None:
    assert notices(current_price=1100, on_hand=1) == [
        NoticeCode.PRICE_CHANGED,
        NoticeCode.AVAILABILITY_CHANGED,
    ]
    assert notices(on_hand=2) == []  # exactly enough stock


@pytest.mark.parametrize(
    ("maximum", "on_hand", "expected"), [(10, 50, 10), (10, 3, 3), (10, 0, 1), (5, 5, 5)]
)
def test_merge_cap(maximum: int, on_hand: int, expected: int) -> None:
    assert merge_cap(maximum, on_hand) == expected


def test_line_total_is_integer_cents() -> None:
    assert line_total(1999, 3) == 5997
    assert isinstance(line_total(1999, 3), int)


class BrokenDatabase:
    def session(self) -> Any:
        raise ConnectionError("database down with secret details")


@pytest.mark.anyio
async def test_a_failing_merge_never_blocks_sign_in_and_logs_no_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    merge = guest_cart_merger(BrokenDatabase(), 10, RATES)  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING):
        await merge(1, "hash")
    assert "ConnectionError" in caplog.text
    assert "secret" not in caplog.text
