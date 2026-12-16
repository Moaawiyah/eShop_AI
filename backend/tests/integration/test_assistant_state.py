"""Conversation lifecycle (ADR-0022 decision 1): isolation, reset, expiry, sign-out, CSRF."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.auth.sessions import hash_token
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import (
    CONVERSATIONS,
    MESSAGES,
    ask,
    assistant_app,
    second_client,
)
from tests.integration.auth_support import FakeClock, register, sign_in

pytestmark = pytest.mark.anyio
QUERY = "a laptop under $1,500"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def test_a_conversation_belongs_to_its_session(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        async with second_client(app) as other:
            unknown = await ask(other, QUERY, "unknownid_0123456789")
            foreign = await ask(other, QUERY, cid)
            foreign_delete = await other.delete(f"{CONVERSATIONS}/{cid}")
        mine = await ask(client, "cheaper please", cid)
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json()["code"] == "conversation_not_found"
    assert foreign.json()["detail"] == unknown.json()["detail"]  # no existence oracle
    assert foreign_delete.status_code == 404
    assert mine.status_code == 200  # the foreign attempts changed nothing


async def test_reset_forgets_the_conversation(database_settings: Settings, catalog: None) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        deleted = await client.delete(f"{CONVERSATIONS}/{cid}")
        after = await ask(client, QUERY, cid)
        again = await client.delete(f"{CONVERSATIONS}/{cid}")
        malformed = await client.delete(f"{CONVERSATIONS}/short")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert after.status_code == 404
    assert again.status_code == 404
    assert malformed.status_code == 422


async def test_idle_expiry_uses_the_clock(database_settings: Settings, catalog: None) -> None:
    clock = FakeClock()
    async with assistant_app(database_settings, clock=clock) as (_, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        clock.advance(minutes=29)
        assert (await ask(client, QUERY, cid)).status_code == 200  # touching resets idle time
        clock.advance(minutes=29)
        assert (await ask(client, QUERY, cid)).status_code == 200
        clock.advance(minutes=31)  # 30 minutes idle is the default
        expired = await ask(client, QUERY, cid)
    assert expired.status_code in {404}


async def test_the_absolute_age_cap_ends_an_active_conversation(
    database_settings: Settings, catalog: None
) -> None:
    clock = FakeClock()
    async with assistant_app(
        database_settings,
        clock=clock,
        ai_conversation_idle_ttl_seconds=600,
        ai_conversation_max_age_seconds=1800,
    ) as (_, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        for _ in range(3):  # always active, never idle for ten minutes
            clock.advance(seconds=500)
            assert (await ask(client, QUERY, cid)).status_code == 200
        clock.advance(seconds=400)  # 1900 seconds after creation
        assert (await ask(client, QUERY, cid)).status_code == 404


async def test_changing_the_ttl_setting_changes_expiry(
    database_settings: Settings, catalog: None
) -> None:
    clock = FakeClock()
    async with assistant_app(
        database_settings, clock=clock, ai_conversation_idle_ttl_seconds=120
    ) as (_, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        clock.advance(seconds=119)
        assert (await ask(client, QUERY, cid)).status_code == 200
        clock.advance(seconds=121)
        assert (await ask(client, QUERY, cid)).status_code == 404


async def test_sign_out_and_sign_in_erase_the_sessions_conversations(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        store = app.state.assistant.conversations
        guest = (await ask(client, QUERY)).json()["conversation_id"]
        guest_hash = hash_token(client.cookies["eshop_session"])
        assert await store.load(guest_hash, guest) is not None
        await register(client)
        assert (await sign_in(client)).status_code == 200  # the guest session is replaced
        assert await store.load(guest_hash, guest) is None
        member = (await ask(client, QUERY)).json()["conversation_id"]
        member_hash = hash_token(client.cookies["eshop_session"])
        assert await store.load(member_hash, member) is not None
        assert (await client.post("/api/v1/auth/sign-out")).status_code in {200, 204}
        assert await store.load(member_hash, member) is None


async def test_conversations_carry_no_identity_and_are_bounded_in_redis(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        session_hash = hash_token(client.cookies["eshop_session"])
        store = app.state.assistant.conversations
        key = store._key(session_hash, cid)
        raw = await app.state.redis.client.get(key)
        ttl = await app.state.redis.client.ttl(key)
    assert key.startswith("eshop:ai:conv:")
    assert cid not in key
    assert session_hash not in key
    assert 0 < ttl <= 1800
    assert b"@" not in raw


async def test_csrf_protects_both_routes(database_settings: Settings, catalog: None) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        client.auto_csrf = False
        no_session = await client.post(MESSAGES, json={"message": QUERY})
        client.auto_csrf = True
        cid = (await ask(client, QUERY)).json()["conversation_id"]  # now a session exists
        client.auto_csrf = False
        missing = await client.post(MESSAGES, json={"message": QUERY})
        wrong = await client.post(MESSAGES, json={"message": QUERY}, headers={"X-CSRF-Token": "x"})
        delete = await client.delete(f"{CONVERSATIONS}/{cid}")
    assert {no_session.status_code, missing.status_code, wrong.status_code} == {403}
    assert delete.status_code == 403
    assert no_session.json()["code"] == "csrf_failed"


async def test_reset_with_an_unavailable_store_is_a_503_not_a_404(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    async def down(*_args: object, **_kwargs: object) -> None:
        raise RedisConnectionError("down")

    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, QUERY)).json()["conversation_id"]
        unknown = await client.delete(f"{CONVERSATIONS}/unknownid_0123456789")
        monkeypatch.setattr(app.state.assistant.conversations, "delete", down)
        failed = await client.delete(f"{CONVERSATIONS}/{cid}")
    assert failed.status_code == 503
    assert failed.json()["code"] == "assistant_unavailable"
    assert failed.headers["retry-after"] == "5"
    assert unknown.status_code == 404  # foreign and unknown stay identical 404s


async def test_reset_is_charged_to_the_assistant_limits(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, rate_limit_assistant_per_session_per_hour=3) as (
        _,
        client,
        _llm,
    ):
        cid = (await ask(client, QUERY)).json()["conversation_id"]  # 1
        codes = [
            (await client.delete(f"{CONVERSATIONS}/unknownid_0123456789")).status_code
            for _ in range(3)  # 2, 3, then over the limit
        ]
    assert codes == [404, 404, 429]
    assert cid
