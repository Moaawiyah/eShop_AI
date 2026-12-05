"""Cart module: guest and customer carts, wishlist and the sign-in cart merge (FR-CART, FR-WISH).

Public interface for other modules (ARCHITECTURE 3.3): `CartService`, `CartOwner`
(`app.modules.cart.service`, `app.modules.cart.domain`) and `guest_cart_merger`
(`app.modules.cart.hooks`). ORM models are private.
"""
