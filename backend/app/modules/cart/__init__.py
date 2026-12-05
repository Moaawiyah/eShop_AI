"""Cart module: guest and customer carts, wishlist and the sign-in cart merge (FR-CART, FR-WISH).

Public interface for other modules (ARCHITECTURE 3.3): `CartService` (including
`checkout_lines` and `clear_cart` for checkout), `CheckoutLine` and `guest_cart_merger`
(`app.modules.cart.hooks`). ORM models and the repository are private.
"""

from app.modules.cart.domain import CheckoutLine
from app.modules.cart.service import CartService

__all__ = ["CartService", "CheckoutLine"]
