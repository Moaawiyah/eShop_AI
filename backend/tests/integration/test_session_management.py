"""Session management API (SHOP-048): listing, ownership, revocation, immediate rejection."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.sessions import hash_token
from tests.conftest import LogCapture
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    random_ip,
    register,
    running_app,
    sign_in,
)

pytestmark = pytest.mark.anyio
ROOT = "/api/v1"
SESSIONS = f"{API}/sessions"
CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120.0 Safari/537.36"
FIREFOX_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0"


@pytest.fixture(autouse=True)
async def _stores(clean_tables: Engine, live_redis: None, database_settings: Settings) -> None:
    """Emptied PostgreSQL tables restart user IDs at 1, so drop sessions earlier tests left
    behind in the (isolated) test Redis database; otherwise they would be listed too."""
    redis = RedisStore(database_settings)
    for pattern in ("eshop:session:*", "eshop:user-sessions:*", "eshop:rl:session-write:*"):
        keys = [key async for key in redis.client.scan_iter(match=pattern)]
        if keys:
            await redis.client.delete(*keys)
    await redis.close()


@asynccontextmanager
async def another_device(
    app: FastAPI, email: str, agent: str = FIREFOX_WIN, password: str = GOOD_PASSWORD
) -> AsyncIterator[CsrfClient]:
    transport = httpx.ASGITransport(app=app, client=(random_ip(), 4321))
    headers = {"User-Agent": agent}
    async with CsrfClient(transport=transport, base_url="http://test", headers=headers) as client:
        assert (await sign_in(client, email, password)).status_code == 200
        yield client


def ids(listing: httpx.Response) -> list[str]:
    return [entry["id"] for entry in listing.json()["sessions"]]


async def test_lists_own_sessions_with_a_device_label_and_the_current_marker(
    database_settings: Settings,
) -> None:
    clock = FakeClock()
    async with running_app(database_settings, clock) as (app, first):
        await register(first)
        first.headers["User-Agent"] = CHROME_MAC
        assert (await sign_in(first)).status_code == 200
        clock.advance(seconds=5)
        async with another_device(app, "ada@example.com") as second:
            listing = await first.get(SESSIONS)
            assert listing.status_code == 200
            assert listing.headers["cache-control"] == "no-store"
            entries = listing.json()["sessions"]
            assert [e["device"] for e in entries] == ["Chrome on macOS", "Firefox on Windows"]
            assert [e["current"] for e in entries] == [True, False]
            assert set(entries[0]) == {"id", "created_at", "last_seen_at", "device", "current"}
            other_view = (await second.get(SESSIONS)).json()["sessions"]
            assert [e["current"] for e in other_view] == [False, True]
            assert [e["id"] for e in other_view] == [e["id"] for e in entries]


async def test_no_token_or_key_hash_is_exposed(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        signin = await sign_in(client)
        token = client.cookies.get("eshop_session") or ""
        assert token
        listing = await client.get(SESSIONS)
        assert token not in listing.text
        assert hash_token(token) not in listing.text
        assert token not in signin.text
        public_id = listing.json()["sessions"][0]["id"]
        assert public_id not in (token, hash_token(token))
        assert "ip" not in {k.lower() for k in listing.json()["sessions"][0]}


async def test_anonymous_callers_get_401(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await client.get(SESSIONS)).status_code == 401
        assert (await client.delete(f"{SESSIONS}/whatever")).status_code == 401
        assert (await client.post(f"{SESSIONS}/revoke-others")).status_code == 401


async def test_revoking_another_session_rejects_it_on_its_next_request(
    database_settings: Settings,
) -> None:
    async with running_app(database_settings) as (app, first):
        await register(first)
        await sign_in(first)
        async with another_device(app, "ada@example.com") as second:
            assert (await second.get(f"{ROOT}/me")).status_code == 200
            target = next(
                e for e in (await first.get(SESSIONS)).json()["sessions"] if not e["current"]
            )
            assert (await first.delete(f"{SESSIONS}/{target['id']}")).status_code == 204
            assert (await second.get(f"{ROOT}/me")).status_code == 401
            assert (await second.get(f"{ROOT}/orders")).status_code == 401
            assert (await first.get(f"{ROOT}/me")).status_code == 200
            assert len((await first.get(SESSIONS)).json()["sessions"]) == 1


async def test_ownership_and_unknown_ids_are_indistinguishable(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, ada):
        await register(ada)
        await sign_in(ada)
        async with running_app(database_settings) as (_, bob):
            await register(bob, "bob@example.com")
            await sign_in(bob, "bob@example.com")
            bobs = ids(await bob.get(SESSIONS))
            foreign = await ada.delete(f"{SESSIONS}/{bobs[0]}")
            unknown = await ada.delete(f"{SESSIONS}/does-not-exist")
            assert (foreign.status_code, unknown.status_code) == (404, 404)
            assert foreign.json()["code"] == unknown.json()["code"] == "session_not_found"
            assert foreign.json()["detail"] == unknown.json()["detail"]
            assert (await bob.get(f"{ROOT}/me")).status_code == 200  # untouched
            assert ids(await ada.get(SESSIONS)) != bobs


async def test_revoke_others_keeps_only_the_current_session(database_settings: Settings) -> None:
    async with running_app(database_settings) as (app, first):
        await register(first)
        await sign_in(first)
        async with (
            another_device(app, "ada@example.com") as second,
            another_device(app, "ada@example.com") as third,
        ):
            response = await first.post(f"{SESSIONS}/revoke-others")
            assert response.json() == {"revoked": 2}
            assert (await second.get(f"{ROOT}/me")).status_code == 401
            assert (await third.get(f"{ROOT}/me")).status_code == 401
            assert (await first.get(f"{ROOT}/me")).status_code == 200
            assert (await first.post(f"{SESSIONS}/revoke-others")).json() == {"revoked": 0}


async def test_revoking_the_current_session_signs_out(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        await sign_in(client)
        current = (await client.get(SESSIONS)).json()["sessions"][0]
        assert current["current"] is True
        response = await client.delete(f"{SESSIONS}/{current['id']}")
        assert response.status_code == 204
        assert "eshop_session=" in response.headers["set-cookie"]
        assert (await client.get(f"{ROOT}/me")).status_code == 401


async def test_stale_members_are_pruned_when_listing(database_settings: Settings) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)
        await sign_in(client)
        redis = app.state.auth.sessions._redis
        user_key = await anext(redis.scan_iter(match="eshop:user-sessions:*"))
        await redis.sadd(user_key, "0" * 64)  # a member whose record has expired
        assert len(await redis.smembers(user_key)) == 2
        assert len((await client.get(SESSIONS)).json()["sessions"]) == 1
        assert len(await redis.smembers(user_key)) == 1


async def test_writes_require_csrf(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        await sign_in(client)
        public_id = (await client.get(SESSIONS)).json()["sessions"][0]["id"]
        client.auto_csrf = False
        assert (await client.delete(f"{SESSIONS}/{public_id}")).status_code == 403
        assert (await client.post(f"{SESSIONS}/revoke-others")).status_code == 403
        wrong = {"X-CSRF-Token": "not-the-token"}
        assert (await client.delete(f"{SESSIONS}/{public_id}", headers=wrong)).status_code == 403
        assert (await client.get(f"{ROOT}/me")).status_code == 200  # nothing was revoked


async def test_writes_are_rate_limited_per_user(database_settings: Settings) -> None:
    settings = database_settings.model_copy(update={"rate_limit_session_write_per_minute": 2})
    async with running_app(settings) as (_, client):
        email = f"limited-{secrets.token_hex(4)}@example.com"
        await register(client, email)
        await sign_in(client, email)
        codes = [(await client.delete(f"{SESSIONS}/unknown")).status_code for _ in range(3)]
        assert codes == [404, 404, 429]
        assert "retry-after" in (await client.post(f"{SESSIONS}/revoke-others")).headers


async def test_staff_revocation_is_audited_and_a_customer_one_is_not(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, _):
        async with another_device(app, "root@example.com") as second:
            assert (await admin.get(f"{ADMIN}/audit")).status_code == 200
            target = next(
                e for e in (await admin.get(SESSIONS)).json()["sessions"] if not e["current"]
            )
            assert (await admin.delete(f"{SESSIONS}/{target['id']}")).status_code == 204
            assert (await second.get(f"{ADMIN}/audit")).status_code == 401  # admin routes too
            assert (await admin.post(f"{SESSIONS}/revoke-others")).json() == {"revoked": 0}
        with clean_tables.connect() as conn:
            rows = conn.execute(
                text("SELECT action, target_type, target_id, changes FROM audit_events")
            ).all()
        assert [r.action for r in rows] == ["session.revoke", "session.revoke"]
        assert rows[0].target_id == target["id"]
        assert rows[1].target_id == "others"
    events = {r.get("security_event") for r in log_capture.records}
    assert {"session_revoked", "sessions_revoked_others"} <= events
    async with signed_in(database_settings, clean_tables, "cust@example.com", role=None) as (
        _,
        customer,
        _,
    ):
        await customer.post(f"{SESSIONS}/revoke-others")
    with clean_tables.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_events")).scalar_one() == 2
