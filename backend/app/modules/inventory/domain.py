"""Availability rule (FR-CAT-010, AC-029): the only stock information customers see."""

from __future__ import annotations

from enum import StrEnum

DEFAULT_LOW_STOCK_THRESHOLD = 5


class Availability(StrEnum):
    IN_STOCK = "in_stock"
    LOW_STOCK = "low_stock"
    OUT_OF_STOCK = "out_of_stock"


def availability_of(on_hand: int, low_stock_threshold: int) -> Availability:
    """Out of stock at zero, low stock up to and including the threshold."""
    if on_hand < 0 or low_stock_threshold < 0:
        raise ValueError("stock values must be non-negative")
    if on_hand == 0:
        return Availability.OUT_OF_STOCK
    if on_hand <= low_stock_threshold:
        return Availability.LOW_STOCK
    return Availability.IN_STOCK


MAX_ADJUSTMENT = 100_000
MAX_ON_HAND = 1_000_000
MAX_LOW_STOCK_THRESHOLD = 10_000
MAX_NOTE_LENGTH = 500


class AdjustmentReason(StrEnum):
    """Reason codes of a back-office adjustment (mandatory; FR-ADM-006)."""

    RECEIVED = "received"
    RETURNED = "returned"
    DAMAGED = "damaged"
    LOST = "lost"
    CORRECTION = "correction"


# Which direction each reason may move stock; a correction may go either way.
_INCREASING = {AdjustmentReason.RECEIVED, AdjustmentReason.RETURNED}
_DECREASING = {AdjustmentReason.DAMAGED, AdjustmentReason.LOST}


def delta_matches_reason(reason: AdjustmentReason, delta: int) -> bool:
    """Receipts and returns add stock, damage and loss remove it, corrections do either."""
    if reason in _INCREASING:
        return delta > 0
    if reason in _DECREASING:
        return delta < 0
    return delta != 0
