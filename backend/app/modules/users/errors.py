"""Users errors mapped to problem details (ARCHITECTURE 3.8)."""

from __future__ import annotations

from app.core.errors import AppError


class AddressNotFoundError(AppError):
    """Unknown and other customers' addresses look the same (object-level authorization)."""

    status_code = 404
    code = "address_not_found"
    title = "Address not found"


class AddressLimitError(AppError):
    status_code = 409
    code = "address_limit_reached"
    title = "Address limit reached"

    def __init__(self, maximum: int) -> None:
        super().__init__(f"You can save at most {maximum} addresses. Delete one first.")
