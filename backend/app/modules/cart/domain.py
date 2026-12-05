"""Pure cart rules: notices and merge limits. No framework or database imports."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class CartOwner:
    """A customer (`user_id`) or a guest session (`guest_hash`); exactly one is set."""

    user_id: int | None = None
    guest_hash: str | None = None


@dataclass(frozen=True, slots=True)
class CheckoutLine:
    """A cart line as the checkout sees it: quantities only; prices come from the catalog."""

    product_id: int
    quantity: int


class NoticeCode(StrEnum):
    PRICE_CHANGED = "price_changed"
    AVAILABILITY_CHANGED = "availability_changed"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class Notice:
    code: NoticeCode
    previous_price_cents: int | None = None
    current_price_cents: int | None = None


def line_notices(
    *, price_when_added: int, current_price: int, is_active: bool, quantity: int, on_hand: int
) -> list[Notice]:
    """What changed since the customer added the line (FR-CART-004, FR-CART-005)."""
    if not is_active:
        return [Notice(NoticeCode.UNAVAILABLE)]
    notices: list[Notice] = []
    if price_when_added != current_price:
        notices.append(Notice(NoticeCode.PRICE_CHANGED, price_when_added, current_price))
    if on_hand < quantity:
        notices.append(Notice(NoticeCode.AVAILABILITY_CHANGED))
    return notices


def merge_cap(max_per_item: int, on_hand: int) -> int:
    """Largest merged quantity: the per-item maximum and the stock, but at least one so that
    a line is never silently dropped (the cart then shows an availability notice)."""
    return max(1, min(max_per_item, on_hand))


def line_total(unit_price_cents: int, quantity: int) -> int:
    return unit_price_cents * quantity
