"""Inventory errors raised to callers inside their transaction (never shown to customers)."""

from __future__ import annotations


class InsufficientStockError(RuntimeError):
    """A decrement found less stock than requested although the rows should be locked."""
