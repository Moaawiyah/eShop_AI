"""Guest cart changes and merges racing a sign-in (FR-CART-003): no false success."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.core.shipping import ShippingRates
from app.modules.cart import CartService
from app.modules.cart.domain import CartOwner
from app.modules.cart.repository import CartRepository
from tests.integration.auth_support import CsrfClient, register, running_app, sign_in
from tests.integration.checkout_race_support import done_or_blocked
from tests.integration.commerce_support import Seed, add_to_cart, scalar, seed_products

pytestmark = pytest.mark.anyio
CART = "/api/v1/cart"
ITEMS = CART + "/items"
EMAIL = "ada@example.com"
GUEST_CARTS = "SELECT count(*) FROM carts WHERE user_id IS NULL"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


@asynccontextmanager
async def shopper_and_guest(settings: Settings) -> AsyncIterator[tuple[CsrfClient, CsrfClient]]:
    """A signed-in customer with a cart, and the same person as a guest elsewhere."""
    async with running_app(settings) as (_, me), running_app(settings) as (_, guest):
        assert (await register(me, EMAIL)).status_code == 202
        assert (await sign_in(me, EMAIL)).status_code == 200
        yield me, guest


def pause(monkeypatch: pytest.MonkeyPatch, cls: type, name: str) -> tuple[Any, asyncio.Event]:
    """Stop `cls.name` before it runs: returns `(entered, release)`."""
    entered, release = asyncio.Event(), asyncio.Event()
    original = getattr(cls, name)

    async def paused(self: Any, *args: Any, **kwargs: Any) -> Any:
        entered.set()
        await release.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(cls, name, paused)
    return entered, release


async def quantities(client: CsrfClient) -> dict[str, int]:
    lines = (await client.get(CART)).json()["lines"]
    return {line["product"]["slug"]: line["quantity"] for line in lines}


CHANGES = {
    "add": ("set_quantity", "PUT", "/items/{spare}", {"quantity": 1}),
    "update": ("set_quantity", "PUT", "/items/{pricey}", {"quantity": 2}),
    "remove": ("remove", "DELETE", "/items/{pricey}", None),
    "accept": ("acknowledge_changes", "POST", "/acknowledge-changes", None),
}


@pytest.mark.parametrize("kind", CHANGES)
@pytest.mark.parametrize("merge_finished", [False, True], ids=["during-merge", "after-merge"])
async def test_a_guest_change_overtaken_by_sign_in_is_refused(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    merge_finished: bool,
) -> None:
    name, method, path, body = CHANGES[kind]
    url = CART + path.format(spare=seed.spare, pricey=seed.pricey)
    async with shopper_and_guest(database_settings) as (me, guest):
        await add_to_cart(me, seed.cheap, 1)
        await add_to_cart(guest, seed.pricey, 1)
        entered, release = pause(monkeypatch, CartService, name)
        change = asyncio.create_task(guest.request(method, url, **({"json": body} if body else {})))
        await entered.wait()  # authenticated as the guest
        if merge_finished:
            assert (await sign_in(guest, EMAIL)).status_code == 200
            release.set()
        else:
            with clean_tables.connect() as holder:  # keeps the merge inside its locks
                holder.execute(text("SELECT id FROM carts WHERE user_id IS NOT NULL FOR UPDATE"))
                merge = asyncio.create_task(sign_in(guest, EMAIL))
                assert await done_or_blocked(merge, clean_tables) == "blocked"
                release.set()
                state = await done_or_blocked(change, clean_tables, waiters=2)
                holder.rollback()
            assert (await merge).status_code == 200
            assert state == "blocked"
        response = await change
        assert (response.status_code, response.json()["code"]) == (409, "cart_changed")
        assert await quantities(me) == {"product-cheap": 1, "product-pricey": 1}
    assert scalar(clean_tables, GUEST_CARTS) == 0


async def test_a_brand_new_guest_cart_is_not_created_after_sign_in(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with shopper_and_guest(database_settings) as (_, guest):
        await guest.get("/api/v1/auth/csrf")  # a guest session without a cart
        entered, release = pause(monkeypatch, CartService, "set_quantity")
        url = f"{ITEMS}/{seed.spare}"
        change = asyncio.create_task(guest.put(url, json={"quantity": 1}))
        await entered.wait()
        assert (await sign_in(guest, EMAIL)).status_code == 200
        release.set()
        assert (await change).status_code == 409
    assert scalar(clean_tables, "SELECT count(*) FROM carts") == 0


async def test_a_change_already_being_saved_is_merged(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A brand-new guest cart is not committed yet when sign-in starts: the merge waits."""
    async with shopper_and_guest(database_settings) as (me, guest):
        await guest.get("/api/v1/auth/csrf")
        entered, release = pause(monkeypatch, CartRepository, "set_item")
        url = f"{ITEMS}/{seed.spare}"
        change = asyncio.create_task(guest.put(url, json={"quantity": 1}))
        await entered.wait()
        merge = asyncio.create_task(sign_in(guest, EMAIL))
        state = await done_or_blocked(merge, clean_tables)
        release.set()
        response, signed_in = await asyncio.gather(change, merge)
        assert state == "blocked"
        assert (response.status_code, signed_in.status_code) == (200, 200)
        assert await quantities(me) == {"product-spare": 1}
    assert scalar(clean_tables, GUEST_CARTS) == 0


@pytest.mark.parametrize("always", [False, True], ids=["once", "every-time"])
async def test_a_guest_cart_deleted_between_insert_and_lock_is_retried(
    database_settings: Settings,
    seed: Seed,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    always: bool,
) -> None:
    """The cleanup job removes an old cart of a live guest: retried, never without limit."""
    original = CartRepository.cart_id
    lookups: list[int] = []

    async def vanishing(self: CartRepository, owner: CartOwner, *, lock: bool = False) -> Any:
        lookups.append(1)
        if always:
            return None
        if len(lookups) == 1:
            with clean_tables.begin() as other:
                other.execute(text("DELETE FROM carts"))
        return await original(self, owner, lock=lock)

    async with running_app(database_settings) as (_, guest):
        await add_to_cart(guest, seed.cheap, 1)
        monkeypatch.setattr(CartRepository, "cart_id", vanishing)
        response = await guest.put(f"{ITEMS}/{seed.spare}", json={"quantity": 1})
    if always:
        assert (response.status_code, response.json()["code"]) == (409, "cart_changed")
        assert len(lookups) == 3
        assert scalar(clean_tables, "SELECT count(*) FROM cart_items") == 1  # nothing written
    else:
        assert response.status_code == 200
        assert [line["quantity"] for line in response.json()["lines"]] == [1]
        assert len(lookups) == 2


async def test_two_merges_of_one_guest_cart_add_it_once(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    guest = "a" * 64
    async with shopper_and_guest(database_settings) as (me, _):
        await add_to_cart(me, seed.cheap, 1)
        user_id = scalar(clean_tables, "SELECT id FROM users")
        async with running_app(database_settings) as (app, _client):

            async def merge() -> None:
                async with app.state.database.session() as session:
                    rates = ShippingRates(599, 1499, 5000)
                    service = CartService(session, max_quantity=10, rates=rates)
                    await service.merge_guest_cart(user_id, guest)

            async with app.state.database.session() as session:
                repository = CartRepository(session)
                cart_id = await repository.ensure_cart(CartOwner(guest_hash=guest))
                await repository.set_item(cart_id, seed.cheap, 2, 1000)
                await session.commit()
            with clean_tables.connect() as holder:
                holder.execute(text("SELECT id FROM carts WHERE user_id IS NOT NULL FOR UPDATE"))
                first = asyncio.create_task(merge())
                assert await done_or_blocked(first, clean_tables) == "blocked"
                second = asyncio.create_task(merge())
                state = await done_or_blocked(second, clean_tables, waiters=2)
                holder.rollback()
            await asyncio.gather(first, second)
        assert state == "blocked"
        assert await quantities(me) == {"product-cheap": 3}
    assert scalar(clean_tables, GUEST_CARTS) == 0
