"""Order state machine, shipping, identifiers and the payment simulator (SHOP-037)."""

from __future__ import annotations

import re
from itertools import product

import pytest

from app.core.countries import COUNTRY_CODES
from app.core.shipping import ShippingMethod, ShippingRates
from app.modules.orders.domain import (
    ORDER_NUMBER_PATTERN,
    TRANSITIONS,
    OrderStatus,
    new_order_number,
    request_hash,
    simulated_tracking_number,
    transition,
)
from app.modules.orders.errors import InvalidTransition
from app.modules.payments import PaymentOutcome, PaymentSimulator

ALLOWED = {
    ("pending_payment", "paid"),
    ("pending_payment", "payment_failed"),
    ("pending_payment", "cancelled"),
    ("paid", "processing"),
    ("paid", "cancelled"),
    ("paid", "refunded"),
    ("processing", "shipped"),
    ("processing", "cancelled"),
    ("shipped", "delivered"),
    ("delivered", "refunded"),
}
PAIRS = list(product(OrderStatus, OrderStatus))


def test_there_are_eight_statuses_and_sixty_four_ordered_pairs() -> None:
    assert len(OrderStatus) == 8
    assert len(PAIRS) == 64
    assert len(ALLOWED) == 10


@pytest.mark.parametrize(("current", "target"), PAIRS, ids=lambda s: s.value)
def test_every_ordered_pair_of_statuses(current: OrderStatus, target: OrderStatus) -> None:
    if (current.value, target.value) in ALLOWED:
        assert transition(current, target) is target
    else:
        with pytest.raises(InvalidTransition) as error:
            transition(current, target)
        assert error.value.status_code == 409
        assert error.value.code == "invalid_transition"


@pytest.mark.parametrize(
    "terminal", [OrderStatus.PAYMENT_FAILED, OrderStatus.CANCELLED, OrderStatus.REFUNDED]
)
def test_terminal_statuses_have_no_exit(terminal: OrderStatus) -> None:
    assert TRANSITIONS[terminal] == frozenset()


RATES = ShippingRates(standard_cents=599, express_cents=1499, free_threshold_cents=5000)


@pytest.mark.parametrize(
    ("method", "subtotal", "expected"),
    [
        (ShippingMethod.STANDARD, 0, 599),
        (ShippingMethod.STANDARD, 4999, 599),
        (ShippingMethod.STANDARD, 5000, 0),
        (ShippingMethod.STANDARD, 100_000, 0),
        (ShippingMethod.EXPRESS, 0, 1499),
        (ShippingMethod.EXPRESS, 100_000, 1499),  # never free
    ],
)
def test_shipping_cost(method: ShippingMethod, subtotal: int, expected: int) -> None:
    assert RATES.cost_cents(method, subtotal) == expected


def test_order_numbers_are_random_and_well_formed() -> None:
    numbers = {new_order_number() for _ in range(200)}
    assert len(numbers) == 200
    assert all(re.fullmatch(ORDER_NUMBER_PATTERN, n) for n in numbers)
    assert all(not set("ILOU") & set(n[3:]) for n in numbers)  # Crockford: no I, L, O, U


def test_tracking_numbers_are_deterministic_and_simulated() -> None:
    first = simulated_tracking_number("ES-ABCDEFGHJK")
    assert first == simulated_tracking_number("ES-ABCDEFGHJK")
    assert first != simulated_tracking_number("ES-ABCDEFGHJM")
    assert re.fullmatch(r"SIM\d{12}", first)


def test_request_hash_ignores_key_order_and_detects_changes() -> None:
    a = request_hash({"x": 1, "y": {"b": 2, "a": 3}})
    assert a == request_hash({"y": {"a": 3, "b": 2}, "x": 1})
    assert a != request_hash({"x": 1, "y": {"a": 3, "b": 4}})
    assert len(a) == 64


def test_country_codes() -> None:
    assert len(COUNTRY_CODES) == 249
    assert {"US", "GB", "DE", "JP"} <= COUNTRY_CODES
    assert not {"XX", "UK", "USA", "us"} & COUNTRY_CODES


@pytest.mark.parametrize("outcome", list(PaymentOutcome))
def test_simulator_returns_the_requested_outcome_deterministically(
    outcome: PaymentOutcome,
) -> None:
    simulator = PaymentSimulator()
    result = simulator.authorize(1999, outcome, attempt_key="k")
    assert result.outcome is outcome
    assert result.approved is (outcome is PaymentOutcome.APPROVED)
    assert result == simulator.authorize(1999, outcome, attempt_key="k")
    assert result.reference != simulator.authorize(1999, outcome, attempt_key="other").reference
    assert re.fullmatch(r"SIM-[0-9A-F]{12}", result.reference)


def test_simulator_rejects_negative_amounts() -> None:
    with pytest.raises(ValueError, match="negative"):
        PaymentSimulator().authorize(-1, PaymentOutcome.APPROVED)
