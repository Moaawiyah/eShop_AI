"""One account holds at most `SESSION_MAX_PER_USER` sessions; the oldest ones end first."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from redis.asyncio.client import Pipeline
from redis.exceptions import WatchError
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.session_cap import MAX_ATTEMPTS
from app.modules.auth.sessions import SessionStore
from tests.integration.admin_support import ROOT_EMAIL
from tests.integration.auth_support import (
    API,
    CsrfClient,
    FakeClock,
    random_ip,
    register,
    replace_cookie,
    running_app,
    sign_in,
)
from tests.integration.mfa_support import (
    MFA,
    clear_redis,
    code_for,
    fresh_client,
    staff_with_mfa,
    start_sign_in,
)

pytestmark = pytest.mark.anyio
SESSION = f"{API}/session"
SESSIONS = f"{API}/sessions"


@pytest.fixture(autouse=True)
async def _stores(
    clean_tables: Engine, live_redis: None, database_settings: Settings
) -> AsyncIterator[None]:
    await clear_redis(database_settings)
    yield
    # User IDs restart with the tables: leave no counter, lockout or session for the next test.
    await clear_redis(database_settings)


def capped(settings: Settings, cap: int = 3) -> Settings:
    return settings.model_copy(update={"session_max_per_user": cap})


async def signed_in(client: CsrfClient) -> bool:
    return bool((await client.get(SESSION)).json()["authenticated"])


@asynccontextmanager
async def store(settings: Settings, clock: FakeClock) -> AsyncIterator[SessionStore]:
    redis = RedisStore(settings)
    try:
        yield SessionStore(redis, settings, clock)
    finally:
        await redis.close()


async def test_signing_in_often_keeps_only_the_newest_sessions(
    database_settings: Settings,
) -> None:
    clock = FakeClock()
    async with running_app(capped(database_settings), clock) as (app, ada):
        await register(ada, "ada@example.com")
        await register(ada, "bob@example.com")
        async with fresh_client(app) as bob:
            await sign_in(bob, "bob@example.com")
            clients = await open_sessions(app, clock, 6)
            try:
                assert [await signed_in(c) for c in clients] == [False] * 3 + [True] * 3
                assert await signed_in(bob)  # another account is unaffected
                listed = (await clients[-1].get(SESSIONS)).json()["sessions"]
                assert len(listed) == 3
                other = next(s for s in listed if not s["current"])
                assert (await clients[-1].delete(f"{SESSIONS}/{other['id']}")).status_code == 204
                assert [await signed_in(c) for c in clients].count(True) == 2
            finally:
                for client in clients:
                    await client.aclose()


async def open_sessions(app: FastAPI, clock: FakeClock, count: int) -> list[CsrfClient]:
    clients = []
    for _ in range(count):
        clock.advance(seconds=1)
        transport = httpx.ASGITransport(app=app, client=(random_ip(), 4321))
        client = CsrfClient(transport=transport, base_url="http://test")
        assert (await sign_in(client, "ada@example.com")).status_code == 200
        clients.append(client)
    return clients


async def test_the_mfa_completion_path_is_capped_too(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(capped(database_settings, 1), clean_tables, clock) as found:
        app, first, _, secret, _ = found
        clock.advance(seconds=31)
        async with fresh_client(app) as second:
            await start_sign_in(second, ROOT_EMAIL)
            done = await second.post(f"{MFA}/verify", json={"code": code_for(secret, clock)})
            assert done.status_code == 200
            assert await signed_in(second)
        assert not await signed_in(first)


async def test_concurrent_sign_ins_never_exceed_the_cap(database_settings: Settings) -> None:
    async with store(capped(database_settings), FakeClock()) as sessions:
        issued = await asyncio.gather(*(sessions.create(user_id=1) for _ in range(12)))
        live = [await sessions.load(item.token) for item in issued]
        assert len([record for record in live if record]) == 3
        assert len(await sessions.member_hashes(1)) == 3


async def test_stale_index_members_do_not_count_against_the_cap(
    database_settings: Settings,
) -> None:
    clock = FakeClock()
    async with store(capped(database_settings), clock) as sessions:
        issued = []
        for _ in range(3):
            clock.advance(seconds=1)
            issued.append(await sessions.create(user_id=1))
        redis = RedisStore(database_settings)
        await redis.client.delete(f"eshop:session:{issued[1].record.id_hash}")  # TTL ran out
        await redis.close()
        newest = await sessions.create(user_id=1)
        assert await sessions.load(issued[0].token)  # still within the cap
        assert await sessions.load(newest.token)
        assert len(await sessions.member_hashes(1)) == 3


async def test_signing_in_again_at_the_cap_ends_no_other_session(
    database_settings: Settings,
) -> None:
    clock = FakeClock()
    async with running_app(capped(database_settings), clock) as (app, ada):
        await register(ada, "ada@example.com")
        clients = await open_sessions(app, clock, 3)
        try:
            old_cookie = clients[2].cookies.get("eshop_session")
            clock.advance(seconds=1)
            assert (await sign_in(clients[2], "ada@example.com")).status_code == 200
            assert [await signed_in(c) for c in clients] == [True] * 3
            assert clients[2].cookies.get("eshop_session") != old_cookie  # still rotated
            replace_cookie(clients[2], str(old_cookie))
            assert not await signed_in(clients[2])
        finally:
            for client in clients:
                await client.aclose()


async def test_completing_mfa_again_at_the_cap_ends_no_other_session(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(capped(database_settings, 2), clean_tables, clock) as found:
        app, first, _, secret, _ = found
        async with fresh_client(app) as second:
            for _ in range(2):
                clock.advance(seconds=31)
                await start_sign_in(second, ROOT_EMAIL)
                code = {"code": code_for(secret, clock)}
                assert (await second.post(f"{MFA}/verify", json=code)).status_code == 200
            assert await signed_in(second)
            assert await signed_in(first)


async def test_an_index_that_never_settles_answers_503(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = 0

    async def conflict(*_: object, **__: object) -> None:
        nonlocal attempts
        attempts += 1
        if attempts > 100:
            raise AssertionError("unbounded retry")
        raise WatchError

    async with running_app(database_settings) as (_, client):
        await register(client, "ada@example.com")
        monkeypatch.setattr(Pipeline, "execute", conflict)
        response = await sign_in(client, "ada@example.com")
    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"
    assert "set-cookie" not in response.headers
    assert attempts == MAX_ATTEMPTS
