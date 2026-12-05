"""Sign-in hook that merges the guest cart into the customer's cart (FR-CART-003).

Registered by the composition root (`app.bootstrap`); the auth module never imports cart.
"""

from __future__ import annotations

import logging

from app.core.shipping import ShippingRates
from app.database.engine import Database
from app.modules.auth.hooks import SignInHook
from app.modules.cart.service import CartService

logger = logging.getLogger(__name__)


def guest_cart_merger(database: Database, max_quantity: int, rates: ShippingRates) -> SignInHook:
    """Best effort: a failure is logged without personal data and never blocks sign-in."""

    async def merge(user_id: int, guest_id_hash: str) -> None:
        try:
            async with database.session() as session:
                await CartService(session, max_quantity=max_quantity, rates=rates).merge_guest_cart(
                    user_id, guest_id_hash
                )
        except Exception as error:
            logger.warning("Guest cart merge failed (%s)", type(error).__name__)

    return merge
