"""Counts checkouts and simulated payments after the transaction has ended (SHOP-088)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from app.core.telemetry import metrics
from app.core.telemetry.catalog import CHECKOUTS, PAYMENTS
from app.modules.orders.errors import (
    CartChangedError,
    CartEmptyError,
    IdempotencyKeyReusedError,
    OutOfStockError,
    ShippingAddressNotFoundError,
)
from app.modules.orders.schemas import OrderResponse

_REFUSALS: dict[type[BaseException], str] = {
    CartChangedError: "cart_changed",
    CartEmptyError: "cart_empty",
    IdempotencyKeyReusedError: "key_reused",
    OutOfStockError: "out_of_stock",
    ShippingAddressNotFoundError: "address_not_found",
}


class Checkout:
    def __init__(self) -> None:
        self.outcome = "error"

    def placed(self, order: OrderResponse, *, created: bool) -> None:
        if not created:
            self.outcome = "replayed"  # counted when it was new
            return
        self.outcome = "paid" if order.payment_outcome == "approved" else "payment_failed"
        if order.payment_outcome is not None:
            metrics.count(PAYMENTS, outcome=order.payment_outcome)


@contextmanager
def observed_checkout() -> Iterator[Checkout]:
    checkout = Checkout()
    try:
        yield checkout
    except BaseException as error:
        checkout.outcome = _REFUSALS.get(type(error), "error")
        raise
    finally:
        metrics.count(CHECKOUTS, outcome=checkout.outcome)
