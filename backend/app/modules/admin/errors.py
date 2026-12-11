"""Admin errors mapped to problem details (ARCHITECTURE 3.8)."""

from __future__ import annotations

from app.core.errors import AppError


class TargetNotFoundError(AppError):
    """One answer for an unknown user and an unknown role: nothing more is revealed."""

    status_code = 404
    code = "target_not_found"
    title = "Not found"

    def __init__(self) -> None:
        super().__init__("The user or role does not exist.")


class LastAdministratorError(AppError):
    status_code = 409
    code = "last_administrator"
    title = "Last administrator"

    def __init__(self) -> None:
        super().__init__("At least one active administrator must remain.")


class CustomerNotFoundError(AppError):
    status_code = 404
    code = "customer_not_found"
    title = "Customer not found"

    def __init__(self) -> None:
        super().__init__("No such account.")


class CannotDisableSelfError(AppError):
    status_code = 409
    code = "cannot_disable_self"
    title = "Cannot disable your own account"

    def __init__(self) -> None:
        super().__init__("You cannot disable the account you are signed in with.")


class InvalidTimeRangeError(AppError):
    status_code = 422
    code = "invalid_time_range"
    title = "Invalid time range"

    def __init__(self) -> None:
        super().__init__("`from` must not be later than `to`.")


class InvalidAnalyticsRangeError(AppError):
    """A custom analytics range that is incomplete, reversed, in the future or too long."""

    status_code = 422
    code = "invalid_analytics_range"
    title = "Invalid analytics range"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
