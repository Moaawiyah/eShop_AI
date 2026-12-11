"""Inventory errors; the adjustment errors map to problem details."""

from __future__ import annotations

from app.core.errors import AppError


class InsufficientStockError(RuntimeError):
    """A decrement found less stock than requested although the rows should be locked."""


class NegativeStockError(AppError):
    status_code = 409
    code = "stock_would_be_negative"
    title = "Stock would be negative"

    def __init__(self) -> None:
        super().__init__("The adjustment would take stock below zero.")


class StockLimitError(AppError):
    status_code = 409
    code = "stock_limit_exceeded"
    title = "Stock limit exceeded"

    def __init__(self) -> None:
        super().__init__("The adjustment would exceed the maximum stock level.")


class InvalidAdjustmentError(AppError):
    status_code = 422
    code = "invalid_adjustment"
    title = "Invalid adjustment"

    def __init__(self) -> None:
        super().__init__("The quantity change does not fit the reason code.")
