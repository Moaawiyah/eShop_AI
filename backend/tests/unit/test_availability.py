"""Availability categories (FR-CAT-010)."""

from __future__ import annotations

import pytest

from app.modules.inventory import Availability, availability_of


@pytest.mark.parametrize(
    ("on_hand", "threshold", "expected"),
    [
        (0, 5, Availability.OUT_OF_STOCK),
        (1, 5, Availability.LOW_STOCK),
        (5, 5, Availability.LOW_STOCK),
        (6, 5, Availability.IN_STOCK),
        (0, 0, Availability.OUT_OF_STOCK),
        (1, 0, Availability.IN_STOCK),
    ],
)
def test_boundaries(on_hand: int, threshold: int, expected: Availability) -> None:
    assert availability_of(on_hand, threshold) is expected


@pytest.mark.parametrize(("on_hand", "threshold"), [(-1, 5), (3, -1)])
def test_negative_values_are_rejected(on_hand: int, threshold: int) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        availability_of(on_hand, threshold)


def test_public_values_are_the_three_categories() -> None:
    assert {a.value for a in Availability} == {"in_stock", "low_stock", "out_of_stock"}
