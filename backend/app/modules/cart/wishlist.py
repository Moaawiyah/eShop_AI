"""Wishlist use cases (FR-WISH-001, FR-WISH-002): customers only, always the caller's own list."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shipping import ShippingRates
from app.modules.cart import presenters
from app.modules.cart.domain import CartOwner
from app.modules.cart.errors import ProductUnavailableError, WishlistFullError
from app.modules.cart.repository import CartRepository
from app.modules.cart.schemas import CartResponse, WishlistEntry, WishlistResponse
from app.modules.cart.service import CartService
from app.modules.catalog import CatalogLookup


class WishlistService:
    def __init__(
        self, session: AsyncSession, *, max_quantity: int, rates: ShippingRates, max_items: int
    ) -> None:
        self._session = session
        self._repository = CartRepository(session)
        self._catalog = CatalogLookup(session)
        self._cart = CartService(session, max_quantity=max_quantity, rates=rates)
        self._max_items = max_items

    async def list(self, user_id: int) -> WishlistResponse:
        """Active products only: draft and archived ones are not public (FR-CAT-006)."""
        entries = await self._repository.wishlist(user_id)
        infos = await self._catalog.by_ids(e.product_id for e in entries)
        return WishlistResponse(
            items=[
                WishlistEntry(
                    product=presenters.product_ref(infos[e.product_id]), added_at=e.added_at
                )
                for e in entries
                if infos[e.product_id].is_active
            ]
        )

    async def add(self, user_id: int, product_id: int) -> WishlistResponse:
        """Idempotent: adding a product twice keeps one entry."""
        info = (await self._catalog.by_ids([product_id])).get(product_id)
        if info is None or not info.is_active:
            raise ProductUnavailableError
        await self._repository.lock_wishlist(user_id)  # serializes the count check
        entries = await self._repository.wishlist(user_id)
        if product_id not in {e.product_id for e in entries} and len(entries) >= self._max_items:
            raise WishlistFullError(self._max_items)
        await self._repository.add_wish(user_id, product_id)
        await self._session.commit()
        return await self.list(user_id)

    async def remove(self, user_id: int, product_id: int) -> WishlistResponse:
        await self._repository.remove_wish(user_id, product_id)
        await self._session.commit()
        return await self.list(user_id)

    async def move_to_cart(self, user_id: int, product_id: int) -> CartResponse:
        """Add one unit to the cart and drop the wishlist entry in one transaction; when
        the product cannot be added (stock), the entry stays."""
        cart = await self._cart.add_if_absent(CartOwner(user_id=user_id), product_id)
        await self._repository.remove_wish(user_id, product_id)
        await self._session.commit()
        return cart
