"""Price approval errors mapped to problem details. Messages are fixed texts."""

from __future__ import annotations

from app.core.errors import AppError


class ApprovalNotFoundError(AppError):
    status_code = 404
    code = "price_approval_not_found"
    title = "Approval not found"

    def __init__(self) -> None:
        super().__init__("The price change approval does not exist.")


class ApprovalNotPendingError(AppError):
    status_code = 409
    code = "price_approval_not_pending"
    title = "Approval already decided"

    def __init__(self, status: str) -> None:
        super().__init__(f"The price change was already {status}.")
