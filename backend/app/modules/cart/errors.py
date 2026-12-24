"""Cart errors mapped to problem details (ARCHITECTURE 3.8). Messages never reveal stock counts."""

from __future__ import annotations

from app.core.errors import AppError


class ProductUnavailableError(AppError):
    """Unknown, draft and archived products cannot be added (FR-CART-002)."""

    status_code = 404
    code = "product_not_found"
    title = "Product not found"


class CartNotSavedError(AppError):
    """The cart was taken over while a change waited (guest sign-in): nothing was written."""

    status_code = 409
    code = "cart_changed"
    title = "Cart changed"

    def __init__(self) -> None:
        super().__init__("Your cart changed, so nothing was saved. Reload your cart and try again.")


class InsufficientStockError(AppError):
    status_code = 409
    code = "insufficient_stock"
    title = "Not enough stock"

    def __init__(self) -> None:
        super().__init__("The requested quantity is not available. Choose a smaller quantity.")


class QuantityLimitError(AppError):
    status_code = 422
    code = "invalid_quantity"
    title = "Quantity not allowed"

    def __init__(self, maximum: int) -> None:
        super().__init__(f"You can order at most {maximum} units of one product.")


class WishlistFullError(AppError):
    status_code = 409
    code = "wishlist_full"
    title = "Wishlist is full"

    def __init__(self, maximum: int) -> None:
        super().__init__(f"Your wishlist can hold at most {maximum} products. Remove one first.")
