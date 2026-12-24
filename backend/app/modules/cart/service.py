"""Cart use cases (ARCHITECTURE 3.4, FR-CART-001 to 005). Each write commits its own transaction.

Prices are never taken from the client: every response recomputes totals from the
catalog's current prices in integer cents (AC-010).

Every change locks the cart row first, as checkout does, so a cart is bought once. A guest
change also takes turns with the sign-in merge and is refused (`cart_changed`, nothing
written) once its session has ended, instead of saving into a cart nobody can reach.
Lock order: order idempotency key, guest session, cart (guest before customer), stock.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shipping import ShippingRates
from app.modules.cart import presenters
from app.modules.cart.domain import CartOwner, CheckoutLine, merge_cap
from app.modules.cart.errors import (
    CartNotSavedError,
    InsufficientStockError,
    ProductUnavailableError,
    QuantityLimitError,
)
from app.modules.cart.repository import CartRepository
from app.modules.cart.schemas import CartResponse
from app.modules.catalog import CatalogLookup
from app.modules.inventory import InventoryService

GuestCheck = Callable[[str], Awaitable[bool]]


async def _no_guest_sessions(_: str) -> bool:
    return False  # fail closed: guest carts change only where sessions can be checked


class CartService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        max_quantity: int,
        rates: ShippingRates,
        guest_is_live: GuestCheck = _no_guest_sessions,
    ) -> None:
        self._session = session
        self._repository = CartRepository(session)
        self._catalog = CatalogLookup(session)
        self._inventory = InventoryService(session)
        self._max_quantity = max_quantity
        self._rates = rates
        self._guest_is_live = guest_is_live

    async def view(self, owner: CartOwner | None) -> CartResponse:
        """The owner's cart; an empty cart when none exists (nothing is created)."""
        cart_id = await self._repository.cart_id(owner) if owner else None
        return await self._build(cart_id)

    async def set_quantity(
        self, owner: CartOwner, product_id: int, quantity: int, *, commit: bool = True
    ) -> CartResponse:
        info = (await self._catalog.by_ids([product_id])).get(product_id)
        if info is None or not info.is_active:
            raise ProductUnavailableError
        if quantity > self._max_quantity:
            raise QuantityLimitError(self._max_quantity)
        if quantity > (await self._inventory.on_hand_for([product_id]))[product_id]:
            raise InsufficientStockError
        await self._take_guest_turn(owner)
        cart_id = await self._repository.ensure_cart(owner)
        await self._repository.set_item(cart_id, product_id, quantity, info.price_cents)
        if commit:
            await self._session.commit()
        return await self._build(cart_id)

    async def add_if_absent(self, owner: CartOwner, product_id: int) -> CartResponse:
        """Put one unit in the cart unless the product already has a line; the caller
        commits (wishlist move-to-cart is one transaction)."""
        cart_id = await self._repository.ensure_cart(owner)
        existing = await self._repository.items(cart_id)
        if any(item.product_id == product_id for item in existing):
            return await self._build(cart_id)
        return await self.set_quantity(owner, product_id, 1, commit=False)

    async def remove(self, owner: CartOwner, product_id: int) -> CartResponse:
        """Remove a line; removing a line that is not there is not an error."""
        await self._take_guest_turn(owner)
        cart_id = await self._repository.cart_id(owner, lock=True)
        if cart_id is not None:
            await self._repository.delete_item(cart_id, product_id)
            await self._session.commit()
        return await self._build(cart_id)

    async def acknowledge_changes(self, owner: CartOwner) -> CartResponse:
        """Accept the current prices: the 'price changed' notices disappear."""
        await self._take_guest_turn(owner)
        cart_id = await self._repository.cart_id(owner, lock=True)
        if cart_id is not None:
            items = await self._repository.items(cart_id)
            infos = await self._catalog.by_ids(i.product_id for i in items)
            await self._repository.accept_prices(
                cart_id, {pid: info.price_cents for pid, info in infos.items()}
            )
            await self._session.commit()
        return await self._build(cart_id)

    async def merge_guest_cart(self, user_id: int, guest_hash: str) -> None:
        """Fold a guest cart into the customer's cart on sign-in (FR-CART-003, AC-011).

        One line per product: quantities are summed and limited to the per-item maximum and
        the stock; the guest cart is deleted. The guest session and cart are locked, so a
        repeated or concurrent merge of the same guest cart does nothing.
        """
        await self._repository.lock_guest(guest_hash)
        guest_id = await self._repository.cart_id(CartOwner(guest_hash=guest_hash), lock=True)
        if guest_id is None:
            return
        lines = await self._repository.items(guest_id)
        if lines:
            target = await self._repository.ensure_cart(CartOwner(user_id=user_id))
            on_hand = await self._inventory.on_hand_for(line.product_id for line in lines)
            for line in lines:
                cap = merge_cap(self._max_quantity, on_hand[line.product_id])
                await self._repository.merge_item(
                    target, line.product_id, line.quantity, line.price_cents_when_added, cap
                )
            await self._repository.touch(target)
        await self._repository.delete_cart(guest_id)
        await self._session.commit()

    async def checkout_lines(self, user_id: int) -> list[CheckoutLine]:
        """The customer's cart lines for checkout (orders module); empty without a cart.

        The cart stays locked until the caller's transaction ends."""
        cart_id = await self._repository.cart_id(CartOwner(user_id=user_id), lock=True)
        items = await self._repository.items(cart_id) if cart_id is not None else []
        return [CheckoutLine(item.product_id, item.quantity) for item in items]

    async def clear_cart(self, user_id: int) -> None:
        """Empty the customer's cart after an order was paid; the caller commits."""
        cart_id = await self._repository.cart_id(CartOwner(user_id=user_id), lock=True)
        if cart_id is not None:
            await self._repository.clear(cart_id)

    async def _take_guest_turn(self, owner: CartOwner) -> None:
        """Sign-in ends the guest session before it merges (auth service), so the check made
        under this lock is true until the change commits or the merge reads it."""
        if owner.guest_hash is None:
            return
        await self._repository.lock_guest(owner.guest_hash)
        if not await self._guest_is_live(owner.guest_hash):
            raise CartNotSavedError

    async def _build(self, cart_id: int | None) -> CartResponse:
        items = await self._repository.items(cart_id) if cart_id is not None else []
        ids = [item.product_id for item in items]
        return presenters.cart_response(
            items,
            await self._catalog.by_ids(ids),
            await self._inventory.on_hand_for(ids),
            self._rates,
        )
