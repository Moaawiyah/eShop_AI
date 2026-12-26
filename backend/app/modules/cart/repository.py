"""Cart and wishlist queries (ADR-0011): bound parameters only, no commits."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import ColumnElement, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cart.domain import CartOwner
from app.modules.cart.errors import CartNotSavedError
from app.modules.cart.models import Cart, CartItem, WishlistItem

ENSURE_ATTEMPTS = 3


def _owned_by(owner: CartOwner) -> ColumnElement[bool]:
    if owner.user_id is not None:
        return Cart.user_id == owner.user_id
    return Cart.guest_token_hash == owner.guest_hash


class CartRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def cart_id(self, owner: CartOwner, *, lock: bool = False) -> int | None:
        """`lock=True` holds the cart row until the transaction ends. Every change of a cart,
        and checkout, takes it before reading or writing lines; a statement issued after the
        lock is granted sees what the previous holder committed (READ COMMITTED)."""
        query = select(Cart.id).where(_owned_by(owner))
        if lock:
            query = query.with_for_update()
        return (await self._session.execute(query)).scalar_one_or_none()

    async def ensure_cart(self, owner: CartOwner) -> int:
        """The owner's cart, created if missing and locked; safe under concurrent creation."""
        for _ in range(ENSURE_ATTEMPTS):  # again only if the cleanup job deleted it meanwhile
            await self._session.execute(
                insert(Cart)
                .values(user_id=owner.user_id, guest_token_hash=owner.guest_hash)
                .on_conflict_do_nothing()
            )
            cart_id = await self.cart_id(owner, lock=True)
            if cart_id is not None:
                return cart_id
        raise CartNotSavedError

    async def items(self, cart_id: int) -> list[CartItem]:
        query = (
            select(CartItem)
            .where(CartItem.cart_id == cart_id)
            .order_by(CartItem.added_at, CartItem.product_id)
        )
        return list((await self._session.scalars(query)).all())

    async def set_item(self, cart_id: int, product_id: int, quantity: int, price: int) -> None:
        """Set the quantity; an existing line keeps the price it was added at."""
        statement = insert(CartItem).values(
            cart_id=cart_id, product_id=product_id, quantity=quantity, price_cents_when_added=price
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[CartItem.cart_id, CartItem.product_id],
                set_={"quantity": statement.excluded.quantity},
            )
        )
        await self.touch(cart_id)

    async def delete_item(self, cart_id: int, product_id: int) -> None:
        await self._session.execute(
            delete(CartItem).where(CartItem.cart_id == cart_id, CartItem.product_id == product_id)
        )
        await self.touch(cart_id)

    async def accept_prices(self, cart_id: int, prices: Mapping[int, int]) -> None:
        for product_id, price in prices.items():
            await self._session.execute(
                update(CartItem)
                .where(CartItem.cart_id == cart_id, CartItem.product_id == product_id)
                .values(price_cents_when_added=price)
            )
        await self.touch(cart_id)

    async def merge_item(
        self, cart_id: int, product_id: int, quantity: int, price: int, cap: int
    ) -> None:
        """Add a guest line; same product: quantities are summed in the database (no lost
        update between concurrent merges) and limited to `cap`."""
        statement = insert(CartItem).values(
            cart_id=cart_id,
            product_id=product_id,
            quantity=min(quantity, cap),
            price_cents_when_added=price,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[CartItem.cart_id, CartItem.product_id],
                set_={"quantity": func.least(CartItem.quantity + statement.excluded.quantity, cap)},
            )
        )

    async def delete_cart(self, cart_id: int) -> None:
        await self._session.execute(delete(Cart).where(Cart.id == cart_id))

    async def clear(self, cart_id: int) -> None:
        await self._session.execute(delete(CartItem).where(CartItem.cart_id == cart_id))
        await self.touch(cart_id)

    async def delete_stale_guest_carts(self, cutoff: datetime, limit: int) -> int:
        """Delete up to `limit` guest carts not updated since `cutoff` (items cascade)."""
        stale = (
            select(Cart.id)
            .where(Cart.guest_token_hash.is_not(None), Cart.updated_at < cutoff)
            .order_by(Cart.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self._session.execute(delete(Cart).where(Cart.id.in_(stale)))
        return int(getattr(result, "rowcount", 0))

    async def touch(self, cart_id: int) -> None:
        await self._session.execute(
            update(Cart).where(Cart.id == cart_id).values(updated_at=func.now())
        )

    async def wishlist(self, user_id: int) -> list[WishlistItem]:
        query = (
            select(WishlistItem)
            .where(WishlistItem.user_id == user_id)
            .order_by(WishlistItem.added_at.desc(), WishlistItem.product_id)
        )
        return list((await self._session.scalars(query)).all())

    async def lock_wishlist(self, user_id: int) -> None:
        """Serialize wishlist additions of one customer until the transaction ends."""
        await self._lock_name(f"wishlist|{user_id}")

    async def lock_guest(self, guest_hash: str) -> None:
        """Make changes and merges of one guest session's cart take turns. Unlike a row lock
        it also covers a cart that does not exist yet or is not committed."""
        await self._lock_name(f"guest-cart|{guest_hash}")

    async def _lock_name(self, name: str) -> None:
        digest = hashlib.sha256(name.encode()).digest()
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(:id)"),
            {"id": int.from_bytes(digest[:8], "big", signed=True)},
        )

    async def add_wish(self, user_id: int, product_id: int) -> None:
        await self._session.execute(
            insert(WishlistItem)
            .values(user_id=user_id, product_id=product_id)
            .on_conflict_do_nothing()
        )

    async def remove_wish(self, user_id: int, product_id: int) -> None:
        await self._session.execute(
            delete(WishlistItem).where(
                WishlistItem.user_id == user_id, WishlistItem.product_id == product_id
            )
        )
