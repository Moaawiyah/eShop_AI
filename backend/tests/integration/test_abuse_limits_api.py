"""Abuse limits found by the M0 to M7 audit (secapp-02, secapp-01, secapp-10; ADR-0014)."""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.rate_limit import RateLimiter, RateRule, RateRules
from tests.integration.auth_support import (
    API,
    register,
    replace_cookie,
    running_app,
    sign_in,
)
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio
CSRF = f"{API}/csrf"
CART_ITEM = "/api/v1/cart/items/999999"  # unknown product: 404 once past the limit


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


def shipped(settings: Settings) -> Settings:
    """The approved sign-in defaults (the other integration tests relax them)."""
    return settings.model_copy(
        update={"rate_limit_signin_per_minute": 5, "rate_limit_signin_account_per_hour": 30}
    )


def unique_email() -> str:
    return f"user-{secrets.token_hex(6)}@example.com"


async def counter(settings: Settings, rule: RateRule, identifier: str) -> int:
    redis = RedisStore(settings)
    try:
        return int(await redis.client.get(RateLimiter._keys(rule, identifier)[0]) or 0)
    finally:
        await redis.close()


async def end_window(settings: Settings, rule: RateRule, identifier: str) -> None:
    redis = RedisStore(settings)
    try:
        await redis.client.delete(RateLimiter._keys(rule, identifier)[0])
    finally:
        await redis.close()


async def test_refused_attempts_from_one_address_do_not_lock_the_account(
    database_settings: Settings,
) -> None:
    settings, victim = shipped(database_settings), unique_email()
    rules = RateRules.from_settings(settings)
    async with running_app(settings) as (_, owner):
        await register(owner, victim)
    async with running_app(settings) as (_, attacker):
        replies = [await sign_in(attacker, victim, "wrong password!") for _ in range(35)]
    assert [r.status_code for r in replies] == [401] * 5 + [429] * 30
    assert await counter(settings, rules.signin_account_hourly, victim) == 5
    assert await counter(settings, rules.signin_account, victim) == 5
    await end_window(settings, rules.signin_account, victim)  # the minute passes
    async with running_app(settings) as (_, owner):
        assert (await sign_in(owner, victim)).status_code == 200


@pytest.mark.parametrize(("per_minute", "per_hour"), [(2, 30), (100, 2)])
async def test_an_attempt_refused_by_one_account_window_charges_neither(
    database_settings: Settings, per_minute: int, per_hour: int
) -> None:
    settings = database_settings.model_copy(
        update={
            "rate_limit_signin_per_minute": per_minute,
            "rate_limit_signin_account_per_hour": per_hour,
        }
    )
    rules, victim, codes = RateRules.from_settings(settings), unique_email(), []
    for _ in range(5):  # a new address each time: only the account limits can refuse
        async with running_app(settings) as (_, client):
            codes.append((await sign_in(client, victim, "wrong password!")).status_code)
    assert codes == [401, 401, 429, 429, 429]
    assert await counter(settings, rules.signin_account, victim) == 2
    assert await counter(settings, rules.signin_account_hourly, victim) == 2


async def test_known_and_unknown_accounts_are_refused_identically(
    database_settings: Settings,
) -> None:
    known, unknown = unique_email(), unique_email()
    async with running_app(shipped(database_settings)) as (_, owner):
        await register(owner, known)
    seen = []
    for email in (known, unknown):
        async with running_app(shipped(database_settings)) as (_, client):
            replies = [await sign_in(client, email, "wrong password!") for _ in range(7)]
        seen.append(
            [(r.status_code, r.json()["detail"], r.headers.get("retry-after")) for r in replies]
        )
    assert seen[0] == seen[1]


async def test_new_guest_sessions_are_limited_per_address(database_settings: Settings) -> None:
    settings = database_settings.model_copy(update={"rate_limit_guest_session_per_minute": 3})
    async with running_app(settings) as (_, client), running_app(settings) as (_, other):
        codes = []
        for _ in range(4):
            client.cookies.clear()
            codes.append((await client.get(CSRF)).status_code)
        assert codes == [200, 200, 200, 429]
        replace_cookie(client, "forged-or-expired")  # not a valid session: still limited
        blocked = await client.get(CSRF)
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "rate_limited"
        assert 1 <= int(blocked.headers["retry-after"]) <= 60
        assert "set-cookie" not in blocked.headers
        assert (await other.get(CSRF)).status_code == 200  # another address


async def test_a_request_with_a_valid_session_is_never_limited(
    database_settings: Settings,
) -> None:
    settings = database_settings.model_copy(update={"rate_limit_guest_session_per_minute": 1})
    async with running_app(settings) as (_, client):
        tokens = {(await client.get(CSRF)).json()["csrf_token"] for _ in range(5)}
        assert len(tokens) == 1
        await register(client, "ada@example.com")
        assert (await sign_in(client)).status_code == 200
        assert [(await client.get(CSRF)).status_code for _ in range(5)] == [200] * 5


async def test_guest_session_limit_fails_closed(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch, redis_down: RedisDown
) -> None:
    async with running_app(database_settings) as (_, client):
        monkeypatch.setattr(RateLimiter, "hit", redis_down)
        response = await client.get(CSRF)
    assert response.status_code == 503
    assert "set-cookie" not in response.headers


async def test_anonymous_cart_writes_are_limited_but_signed_in_ones_are_not(
    database_settings: Settings,
) -> None:
    settings = database_settings.model_copy(update={"rate_limit_guest_cart_write_per_minute": 2})
    body = {"quantity": 1}
    async with running_app(settings) as (_, client):
        codes = [(await client.put(CART_ITEM, json=body)).status_code for _ in range(2)]
        codes.append((await client.delete(CART_ITEM)).status_code)
        assert codes == [404, 404, 429]
        client.cookies.clear()  # a new guest session does not reset the address counter
        assert (await client.put(CART_ITEM, json=body)).status_code == 429
        assert (await client.post("/api/v1/cart/acknowledge-changes")).status_code == 429
        assert (await client.get("/api/v1/cart")).status_code == 200  # reads are not limited
        await register(client, "ada@example.com")
        assert (await sign_in(client)).status_code == 200
        codes = [(await client.put(CART_ITEM, json=body)).status_code for _ in range(4)]
    assert codes == [404] * 4
