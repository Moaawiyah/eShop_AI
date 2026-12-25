"""A request never needs a second pooled connection while it holds one (ARCHITECTURE 3.6).

If it did, as many such requests as the pool has connections would wait for each other until the
pool timeout: the sign-in cart merge once did, and parallel guest sign-ins answered 503.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, event
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.mail.memory import MemoryEmailSender
from tests.integration.admin_support import ROOT_EMAIL, signed_in
from tests.integration.assistant_support import assistant_settings
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    register,
    sign_in,
)
from tests.integration.commerce_support import (
    Seed,
    add_to_cart,
    paid_order,
    scalar,
    seed_products,
)
from tests.integration.mfa_support import (
    MFA,
    clear_redis,
    code_for,
    enroll,
    fresh_client,
    start_sign_in,
    with_mfa_key,
)
from tests.integration.reset_support import (
    CONFIRM,
    NEW_PASSWORD,
    REQUEST,
    deliver_pending,
    reset_settings,
    token_from,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Every test here needs Redis (sessions) next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


@contextmanager
def peak_connections(app: FastAPI) -> Iterator[list[int]]:
    """The most connections of the app's pool checked out at once, in `[0]`. Requests are sent
    one at a time, so more than one means a single request held two."""
    engine = app.state.database.engine
    peak = [0]

    def checked_out(*_: Any) -> None:
        peak[0] = max(peak[0], engine.pool.checkedout())

    event.listen(engine.sync_engine, "checkout", checked_out)
    try:
        yield peak
    finally:
        event.remove(engine.sync_engine, "checkout", checked_out)


@asynccontextmanager
async def guests_with_carts(
    app: FastAPI, seed: Seed, count: int
) -> AsyncIterator[list[CsrfClient]]:
    contexts = [fresh_client(app) for _ in range(count)]
    clients = [await context.__aenter__() for context in contexts]
    try:
        for number, client in enumerate(clients):
            assert (await register(client, f"shopper{number}@example.com")).status_code == 202
            await add_to_cart(client, seed.cheap, 1)
        yield clients
    finally:
        for context in contexts:
            await context.__aexit__(None, None, None)


async def test_more_parallel_guest_sign_ins_than_the_pool_holds_all_succeed(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    capacity = database_settings.database_pool_size + database_settings.database_max_overflow
    async with (
        signed_in(database_settings, clean_tables) as (app, _, _),
        guests_with_carts(app, seed, capacity + 4) as guests,
    ):
        # Deterministic overlap: no cart merge starts until a pool's worth of sign-ins
        # have reached the hooks, so each of them is as far as it gets at the same time.
        (merge,), arrived, gate = app.state.auth.sign_in_hooks, [], asyncio.Event()

        async def rendezvous(user_id: int, guest_id_hash: str) -> None:
            arrived.append(user_id)
            if len(arrived) >= capacity:
                gate.set()
            await gate.wait()
            await merge(user_id, guest_id_hash)

        object.__setattr__(app.state.auth, "sign_in_hooks", [rendezvous])
        started = time.monotonic()
        sign_ins = [
            asyncio.create_task(sign_in(client, f"shopper{number}@example.com"))
            for number, client in enumerate(guests)
        ]
        async with asyncio.timeout(10):
            await gate.wait()
        async with fresh_client(app) as visitor:
            asked = time.monotonic()
            assert (await visitor.get("/api/v1/products")).status_code == 200
            assert time.monotonic() - asked < 5
        statuses = [response.status_code for response in await asyncio.gather(*sign_ins)]
        assert statuses == [200] * len(guests)
        assert time.monotonic() - started < 10
        # Every merge happened: a failed one is silent and would pass the checks above.
        merged = "SELECT count(*) FROM cart_items i JOIN carts c ON c.id = i.cart_id "
        assert scalar(clean_tables, merged + "WHERE c.user_id IS NOT NULL") == len(guests)
        assert scalar(clean_tables, "SELECT count(*) FROM carts WHERE user_id IS NULL") == 0


async def test_shopper_requests_hold_at_most_one_connection(
    database_settings: Settings, seed: Seed, clean_tables: Engine
) -> None:
    settings = assistant_settings(reset_settings(database_settings))
    async with signed_in(settings, clean_tables) as (app, _, _), fresh_client(app) as client:
        with peak_connections(app) as peak:
            email = "ada@example.com"
            await add_to_cart(client, seed.cheap, 1)
            assert (await register(client, email)).status_code == 202
            assert (await sign_in(client, email, "not the password at all")).status_code == 401
            assert (await sign_in(client, email)).status_code == 200  # guest cart merge
            assert (await client.get("/api/v1/cart")).json()["lines"]
            await paid_order(client, seed.cheap, 1)
            message = {"message": "a laptop under 2000 dollars"}
            assert (await client.post("/api/v1/assistant/messages", json=message)).is_success
            assert (await client.get(f"{API}/session")).status_code == 200
            changed = {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD}
            assert (await client.post(f"{API}/password", json=changed)).status_code == 204
            assert (await client.post(f"{API}/sign-out")).status_code == 204
            assert (await client.post(REQUEST, json={"email": email})).is_success
            await app.state.security_audit.flush()
        assert peak == [1]


async def test_password_reset_holds_at_most_one_connection(
    database_settings: Settings, seed: Seed, clean_tables: Engine, session: AsyncSession
) -> None:
    settings = reset_settings(database_settings)
    sender, worker = MemoryEmailSender(), Database(settings)
    try:
        async with signed_in(settings, clean_tables) as (app, _, _), fresh_client(app) as client:
            assert (await register(client, "ada@example.com")).status_code == 202
            with peak_connections(app) as peak:
                body = {"email": "ada@example.com"}
                assert (await client.post(REQUEST, json=body)).is_success
                await deliver_pending(
                    settings, worker.sessions, sender, app.state.auth.sessions.now()
                )
                confirm = {"token": token_from(sender), "new_password": NEW_PASSWORD}
                assert (await client.post(CONFIRM, json=confirm)).is_success
            assert peak == [1]
    finally:
        await worker.dispose()


async def test_mfa_sign_in_holds_at_most_one_connection(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    settings = with_mfa_key(database_settings)
    await clear_redis(settings)
    async with signed_in(settings, clean_tables, clock=clock) as (app, staff, _):
        with peak_connections(app) as peak:
            secret, _codes = await enroll(staff, clock)
            clock.advance(seconds=31)
            async with fresh_client(app) as client:
                assert (await start_sign_in(client, ROOT_EMAIL)).json()["mfa_required"]
                verify = {"code": code_for(secret, clock)}
                assert (await client.post(f"{MFA}/verify", json=verify)).status_code == 200
            await app.state.security_audit.flush()
        assert peak == [1]
