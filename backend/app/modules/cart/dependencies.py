"""Cart dependencies: owner resolution from the session and service construction."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import Depends, Request, Response
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.shipping import ShippingRates
from app.database.session import SessionDep
from app.modules.auth.dependencies import Components, CurrentSession
from app.modules.auth.errors import NotAuthenticatedError, StaffAccountError
from app.modules.auth.sessions import SessionRecord
from app.modules.cart.domain import CartOwner
from app.modules.cart.service import CartService
from app.modules.cart.wishlist import WishlistService
from app.platform.rate_limit_http import enforce, get_limiter, get_rules, visitor_network


def no_store(response: Response) -> None:
    """Carts are personal data: never cached by browsers or shared caches."""
    response.headers["Cache-Control"] = "no-store"


def _max_quantity(request: Request) -> int:
    return int(request.app.state.settings.cart_max_quantity_per_item)


def _rates(request: Request) -> ShippingRates:
    settings = request.app.state.settings
    return ShippingRates(
        standard_cents=settings.shipping_standard_cents,
        express_cents=settings.shipping_express_cents,
        free_threshold_cents=settings.free_shipping_threshold_cents,
    )


def get_cart_service(request: Request, session: SessionDep, auth: Components) -> CartService:
    async def guest_is_live(id_hash: str) -> bool:
        # Asked while the cart lock and its database connection are held, so the wait is one
        # socket timeout in total, without the retry. Late means 503 and nothing written.
        try:
            async with asyncio.timeout(request.app.state.settings.redis_timeout_seconds):
                return await auth.sessions.peek(id_hash) is not None
        except TimeoutError as error:
            raise RedisTimeoutError("Session check timed out") from error

    return CartService(
        session,
        max_quantity=_max_quantity(request),
        rates=_rates(request),
        guest_is_live=guest_is_live,
    )


def get_wishlist_service(request: Request, session: SessionDep) -> WishlistService:
    settings = request.app.state.settings
    return WishlistService(
        session,
        max_quantity=_max_quantity(request),
        rates=_rates(request),
        max_items=settings.wishlist_max_items,
    )


async def limit_guest_cart_write(request: Request, current: CurrentSession) -> None:
    """Cart writes without a signed-in user are limited per client network (secapp-10)."""
    if current is None or current.user_id is None:
        await enforce(
            get_limiter(request),
            [(get_rules(request).guest_cart_write, visitor_network(request))],
            route="/cart",
        )


def optional_owner(record: CurrentSession) -> CartOwner | None:
    """The caller's cart owner; None without any session (reads then see an empty cart)."""
    if record is None:
        return None
    return owner_of(record)


def owner_of(record: SessionRecord) -> CartOwner:
    if record.is_staff:  # back-office accounts are not shoppers (PRD section 5)
        raise StaffAccountError
    if record.user_id is not None:
        return CartOwner(user_id=record.user_id)
    return CartOwner(guest_hash=record.id_hash)


def required_owner(record: CurrentSession) -> CartOwner:
    if record is None:  # unreachable behind CSRF; defensive
        raise NotAuthenticatedError
    return owner_of(record)


CartServiceDep = Annotated[CartService, Depends(get_cart_service)]
WishlistServiceDep = Annotated[WishlistService, Depends(get_wishlist_service)]
OptionalOwner = Annotated[CartOwner | None, Depends(optional_owner)]
RequiredOwner = Annotated[CartOwner, Depends(required_owner)]
