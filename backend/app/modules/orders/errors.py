"""Order errors mapped to problem details (ARCHITECTURE 3.8). Messages never reveal stock counts."""

from __future__ import annotations

from app.core.errors import AppError


class InvalidTransition(AppError):  # noqa: N818 - the name the state machine tests use
    """The order state machine does not allow the requested status change (FR-ORD-002)."""

    status_code = 409
    code = "invalid_transition"
    title = "Status change not allowed"

    def __init__(self) -> None:
        super().__init__("The order cannot move to that status from its current status.")


class CartEmptyError(AppError):
    status_code = 409
    code = "cart_empty"
    title = "Cart is empty"

    def __init__(self) -> None:
        super().__init__("Your cart is empty. Add a product before checking out.")


class CartChangedError(AppError):
    """Prices or shipping differ from what the customer confirmed (FR-CHK-003)."""

    status_code = 409
    code = "cart_changed"
    title = "Cart changed"

    def __init__(self) -> None:
        super().__init__("Prices in your cart changed. Review the updated total and try again.")


class OutOfStockError(AppError):
    status_code = 409
    code = "out_of_stock"
    title = "Out of stock"

    def __init__(self) -> None:
        super().__init__("Some items are no longer available in the requested quantity.")


class ShippingAddressNotFoundError(AppError):
    """`address_id` is unknown or belongs to another customer (indistinguishable)."""

    status_code = 404
    code = "address_not_found"
    title = "Address not found"


class OrderNotFoundError(AppError):
    """Unknown and other customers' orders look the same (AC-018): never 403."""

    status_code = 404
    code = "order_not_found"
    title = "Order not found"


class IdempotencyKeyReusedError(AppError):
    status_code = 409
    code = "idempotency_key_reused"
    title = "Idempotency key reused"

    def __init__(self) -> None:
        super().__init__("This Idempotency-Key was already used with a different request.")
