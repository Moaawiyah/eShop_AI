"""PostgreSQL accepts connections but never answers, like a paused server (ARCHITECTURE 12.5).

Every request gets the safe 503 well before the frontend proxy gives up (10 s), whatever state
the pool is in, and the application recovers without a restart.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from httpx2 import Response
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.auth_support import API, CsrfClient, register, running_app, sign_in
from tests.integration.commerce_support import ADDRESS, STANDARD_SHIPPING, seed_products
from tests.redis_fault_proxy import FaultProxy, fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]

BOUND_SECONDS = 7.5  # expected about 6 s; the frontend proxy gives up at 10 s
READ = "/api/v1/categories"


@dataclass
class Silent:
    proxy: FaultProxy
    app: FastAPI
    client: CsrfClient


@asynccontextmanager
async def app_behind_proxy(settings: Settings) -> AsyncIterator[Silent]:
    async with fault_proxy((settings.postgres_host, settings.postgres_port)) as proxy:
        proxied = settings.model_copy(
            update={"postgres_host": "127.0.0.1", "postgres_port": proxy.port}
        )
        async with running_app(proxied) as (app, client):
            app.state.readiness.mark_ready()
            yield Silent(proxy, app, client)


async def timed(call: Awaitable[Response]) -> tuple[Response, float]:
    started = time.monotonic()
    async with asyncio.timeout(20):  # without a limit in the application it never ends
        response = await call
    return response, time.monotonic() - started


def assert_unavailable(response: Response) -> dict[str, Any]:
    assert response.status_code == 503, response.text
    body: dict[str, Any] = response.json()
    assert body["code"] == "service_unavailable"
    assert response.headers["retry-after"] == "5"
    return body


async def recovered(silent: Silent) -> None:
    silent.proxy.hung = silent.proxy.lose_answers = False
    status = 0
    async with asyncio.timeout(10):
        while status != 200:
            await asyncio.sleep(0.1)
            status = (await silent.client.get(READ)).status_code


@pytest.mark.parametrize("pool", ["warm", "cold"])
async def test_parallel_requests_get_a_503_in_time_and_the_next_ones_at_once(
    pool: str, database_settings: Settings, migrated: Engine
) -> None:
    async with app_behind_proxy(database_settings) as silent:
        if pool == "warm":
            warm = await asyncio.gather(*(silent.client.get(READ) for _ in range(10)))
            assert {response.status_code for response in warm} == {200}
        silent.proxy.hung = True
        # More than the pool holds (5 + 5): the others wait for a connection first.
        answers = await asyncio.gather(*(timed(silent.client.get(READ)) for _ in range(15)))
        for response, seconds in answers:
            assert_unavailable(response)
            assert seconds < BOUND_SECONDS
        later = await asyncio.gather(*(timed(silent.client.get(READ)) for _ in range(15)))
        for response, seconds in later:
            assert_unavailable(response)
            assert seconds < 1
        await recovered(silent)


async def test_probes_before_the_first_requests_change_nothing(
    database_settings: Settings, migrated: Engine
) -> None:
    """The review's case: three warm connections, two readiness probes, two product requests."""
    products = "/api/v1/products?q=laptop"
    async with app_behind_proxy(database_settings) as silent:
        await asyncio.gather(*(silent.client.get(products) for _ in range(3)))
        assert silent.app.state.database.engine.pool.checkedin() >= 3
        silent.proxy.hung = True
        for _ in range(2):
            assert (await silent.client.get("/health/ready")).status_code == 503
        for _ in range(2):
            response, seconds = await timed(silent.client.get(products))
            assert_unavailable(response)
            assert seconds < BOUND_SECONDS
        await recovered(silent)


async def test_only_one_request_at_a_time_tries_again(
    database_settings: Settings, migrated: Engine
) -> None:
    async with app_behind_proxy(database_settings) as silent:
        silent.proxy.hung = True
        assert_unavailable(await silent.client.get(READ))
        await asyncio.sleep(2.2)  # the pause between two attempts is over
        attempts = silent.proxy.accepted
        answers = await asyncio.gather(*(timed(silent.client.get(READ)) for _ in range(8)))
        assert sorted(seconds > 1 for _, seconds in answers) == [False] * 7 + [True]
        assert silent.proxy.accepted == attempts + 1


async def test_silence_in_the_middle_of_a_request(
    database_settings: Settings, migrated: Engine
) -> None:
    async with app_behind_proxy(database_settings) as silent:
        assert (await silent.client.get(READ)).status_code == 200
        silent.proxy.hang_on(b"categories")  # the connection check before it still works
        response, seconds = await timed(silent.client.get(READ))
        assert silent.proxy.hung
        body = assert_unavailable(response)
        assert "may have been saved" not in body["detail"]
        assert seconds < BOUND_SECONDS
        await recovered(silent)


async def test_a_commit_without_an_answer_is_not_reported_as_failed(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """The order was stored and only the answer was lost: say so, and replay it for the same key."""
    direct = Database(database_settings)
    async with direct.session() as session:
        seed = await seed_products(session)
    await direct.dispose()
    async with app_behind_proxy(database_settings) as silent:
        client = silent.client
        assert (await register(client)).status_code == 202
        assert (await sign_in(client)).status_code == 200
        await client.put(f"/api/v1/cart/items/{seed.cheap}", json={"quantity": 2})
        token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        headers = {"X-CSRF-Token": token, "Idempotency-Key": "silent-postgres-order-1"}
        order = {
            "shipping_address": ADDRESS,
            "shipping_method": "standard",
            "payment_outcome": "approved",
            "expected_total_cents": 2 * 1000 + STANDARD_SHIPPING,
        }
        silent.proxy.lose_answers_on(b"COMMIT")
        response, seconds = await timed(client.post("/api/v1/orders", json=order, headers=headers))
        assert silent.proxy.lose_answers
        body = assert_unavailable(response)
        assert "may have been saved" in body["detail"]
        assert seconds < BOUND_SECONDS
        await recovered(silent)
        replay = await client.post("/api/v1/orders", json=order, headers=headers)
        assert replay.status_code in (200, 201), replay.text
    with clean_tables.connect() as conn:
        numbers = conn.execute(text("SELECT order_number FROM orders")).scalars().all()
        stock = conn.execute(
            text("SELECT on_hand FROM inventory_items WHERE product_id = :id"), {"id": seed.cheap}
        ).scalar_one()
    assert numbers == [replay.json()["order_number"]]
    assert stock == 48


async def test_the_statement_limit_still_decides_for_a_server_that_answers(
    database_settings: Settings, migrated: Engine
) -> None:
    """A slow statement is ended by PostgreSQL, not by the client, and trips nothing."""
    async with running_app(database_settings) as (app, client):
        async with app.state.database.session() as session:
            await session.execute(text("SELECT pg_sleep(4)"))
            with pytest.raises(DBAPIError) as error:
                await session.execute(text("SELECT pg_sleep(20)"))
        assert getattr(error.value.orig, "sqlstate", None) == "57014"  # query_canceled
        assert (await client.get(READ)).status_code == 200


async def test_other_processes_have_no_answer_limit(
    database_settings: Settings, migrated: Engine
) -> None:
    """Worker, seeder and commands keep the server's own limit, however long it is."""
    settings = database_settings.model_copy(update={"database_statement_timeout_ms": 60_000})
    database = Database(settings)
    try:
        async with database.session() as session:
            assert await session.scalar(text("SELECT 1 FROM pg_sleep(8)")) == 1
    finally:
        await database.dispose()


async def test_a_cancelled_call_does_not_wait_for_a_silent_server(
    database_settings: Settings, migrated: Engine
) -> None:
    """A tool or shutdown limit really ends the call; psycopg alone needs about 10 s more."""
    async with fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as p:
        proxied = database_settings.model_copy(
            update={"postgres_host": "127.0.0.1", "postgres_port": p.port}
        )
        database = Database(proxied)
        async with database.session() as session:
            await session.execute(text("SELECT 1"))
            p.hung = True
            started = time.monotonic()
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.2):
                    await session.execute(text("SELECT 2"))
            assert time.monotonic() - started < 3
        await database.dispose()
