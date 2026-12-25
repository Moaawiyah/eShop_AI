"""A Redis that hangs (accepts, never answers) per route (vale2e-01, ARCHITECTURE 12.5).

Search fails open; sign-in, registration, cart and checkout answer 503 with `Retry-After`.
Nothing is granted or written, and every answer arrives well below the proxy's 10 s limit.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.auth_support import API, CsrfClient, register, running_app, sign_in
from tests.integration.commerce_support import ADDRESS, Seed, seed_products
from tests.redis_fault_proxy import FaultProxy, fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]

BOUND_SECONDS = 8.0  # expected about 4.3 s; the frontend proxy gives up at 10 s
ORDER = {"address": ADDRESS, "shipping_method": "standard", "payment_outcome": "approved"}


@dataclass
class Hung:
    proxy: FaultProxy
    app: FastAPI
    client: CsrfClient

    async def csrf(self) -> dict[str, str]:
        response = await self.client.get(f"{API}/csrf")
        return {"X-CSRF-Token": response.json()["csrf_token"]}


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


@asynccontextmanager
async def behind_proxy(settings: Settings) -> AsyncIterator[Hung]:
    async with fault_proxy((settings.redis_host, settings.redis_port)) as proxy:
        proxied = settings.model_copy(update={"redis_host": "127.0.0.1", "redis_port": proxy.port})
        async with running_app(proxied) as (app, client):
            yield Hung(proxy, app, client)


async def timed(call: Awaitable[httpx.Response]) -> httpx.Response:
    started = time.monotonic()
    response = await call
    assert time.monotonic() - started < BOUND_SECONDS
    return response


def assert_unavailable(response: httpx.Response) -> None:
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "service_unavailable"
    assert response.headers["retry-after"] == "5"
    assert "set-cookie" not in response.headers


def count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


@pytest.mark.parametrize(
    "route", ["search", "csrf", "register", "sign-in", "cart-read", "cart-write", "checkout"]
)
async def test_a_hung_redis_answers_in_time(
    route: str, database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    async with behind_proxy(database_settings) as hung:
        client = hung.client
        headers: dict[str, str] = {}
        if route in ("checkout", "cart-read", "cart-write"):
            assert (await register(client)).status_code == 202
            assert (await sign_in(client)).status_code == 200
            item = f"/api/v1/cart/items/{seed.cheap}"
            added = await client.put(item, json={"quantity": 1})
            assert added.status_code == 200
        if route not in ("search", "csrf"):
            headers = await hung.csrf()
        users = count(clean_tables, "users")
        hung.proxy.hung = True
        calls = {
            "search": lambda: client.get("/api/v1/search", params={"q": "product"}),
            "csrf": lambda: client.get(f"{API}/csrf"),
            "register": lambda: register(client, "new@example.com", headers=headers),
            "sign-in": lambda: sign_in(client, headers=headers),
            "cart-read": lambda: client.get("/api/v1/cart"),
            "cart-write": lambda: client.put(
                f"/api/v1/cart/items/{seed.spare}", json={"quantity": 1}, headers=headers
            ),
            "checkout": lambda: client.post(
                "/api/v1/orders",
                json=ORDER,
                headers={**headers, "Idempotency-Key": "hung-redis-checkout-1"},
            ),
        }
        request = asyncio.create_task(timed(calls[route]()))
        await asyncio.sleep(1.0)  # while it waits for Redis, no database connection is held
        if route != "search":
            assert hung.app.state.database.engine.pool.checkedout() == 0
        response = await request

    if route == "search":
        assert response.status_code == 200, response.text
        assert "items" in response.json()  # a normal result page, not a problem
    else:
        assert_unavailable(response)
    assert count(clean_tables, "users") == users
    assert count(clean_tables, "orders") == 0
    assert count(clean_tables, "cart_items") == (route in ("checkout", "cart-read", "cart-write"))


async def test_hang_during_a_guest_cart_write_releases_the_database_early(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    """N-01: the session is checked again while the cart lock and its connection are held."""
    async with behind_proxy(database_settings) as hung:
        headers = await hung.csrf()
        hung.proxy.hang_on(b"eshop:session:", occurrence=2)  # the check inside the lock
        started = time.monotonic()
        response = await hung.client.put(
            f"/api/v1/cart/items/{seed.cheap}", json={"quantity": 1}, headers=headers
        )
        elapsed = time.monotonic() - started
    assert_unavailable(response)
    assert hung.proxy.hung
    assert elapsed < 3.8  # one socket timeout in total (2 s), not one per attempt (4.3 s)
    assert count(clean_tables, "cart_items") == 0


async def test_hang_after_sign_in_counts_every_best_effort_call(
    database_settings: Settings, seed: Seed
) -> None:
    """The new session exists when Redis stops: the conversation cleanup and the rate limit
    refund both fail, and together they still fit the bound."""
    async with behind_proxy(database_settings) as hung:
        assert (await register(hung.client)).status_code == 202
        headers = await hung.csrf()
        hung.proxy.hang_on(b"eshop:ai:sess:")
        response = await timed(sign_in(hung.client, headers=headers))
    assert hung.proxy.hung
    assert response.status_code == 200


async def test_hang_inside_the_session_write_ends_the_transaction_in_time(
    database_settings: Settings, seed: Seed
) -> None:
    """Redis stops after WATCH: redis-py reports a lost watch, so the write starts once more.
    That is one timeout plus a full failed call (about 6.3 s), and no session is issued."""
    async with behind_proxy(database_settings) as hung:
        assert (await register(hung.client)).status_code == 202
        headers = await hung.csrf()
        hung.proxy.hang_on(b"eshop:user-sessions:", occurrence=2)  # the read after WATCH
        response = await timed(sign_in(hung.client, headers=headers))
    assert hung.proxy.hung
    assert_unavailable(response)
