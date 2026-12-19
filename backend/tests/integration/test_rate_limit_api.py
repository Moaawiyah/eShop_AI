"""Rate limits on the HTTP API (SHOP-033; AC-003, FR-AUTH-006, NFR-SEC-015)."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import httpx2 as httpx
import pytest
from sqlalchemy import Engine
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.main import create_app
from app.platform.rate_limit import RateLimiter, RateRule, RateRules
from tests.conftest import LogCapture
from tests.integration.auth_support import (
    API,
    CHEAP_HASHER,
    CsrfClient,
    random_ip,
    register,
    running_app,
    sign_in,
)
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


def unique_email() -> str:
    return f"user-{secrets.token_hex(6)}@example.com"


def limited(settings: Settings, **limits: int) -> Settings:
    return settings.model_copy(update=limits)


async def test_sixth_sign_in_for_one_account_within_a_minute_is_rejected(
    database_settings: Settings, log_capture: LogCapture
) -> None:
    settings, email = limited(database_settings, rate_limit_signin_per_minute=5), unique_email()
    async with running_app(settings, client_ip=random_ip()) as (_, client):
        statuses = [(await sign_in(client, email, "wrong password!")).status_code for _ in range(5)]
        assert statuses == [401] * 5
        blocked = await sign_in(client, email, "wrong password!")
    assert blocked.status_code == 429
    assert blocked.headers["content-type"] == "application/problem+json"
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    body = blocked.json()
    assert (body["code"], body["correlation_id"]) == (
        "rate_limited",
        blocked.headers["x-request-id"],
    )
    assert email not in blocked.text
    events = [r for r in log_capture.records if r.get("security_event") == "rate_limited"]
    assert events
    assert email not in log_capture.text


async def test_the_correct_password_is_rejected_while_limited(
    database_settings: Settings,
) -> None:
    settings = limited(database_settings, rate_limit_signin_per_minute=5)
    email = unique_email()
    async with running_app(settings) as (_, client):
        await register(client, email)
        for _ in range(5):
            await sign_in(client, email, "wrong password!")
        assert (await sign_in(client, email)).status_code == 429


async def test_account_limit_holds_when_the_attacker_rotates_addresses(
    database_settings: Settings,
) -> None:
    settings, email = limited(database_settings, rate_limit_signin_per_minute=5), unique_email()
    codes: list[int] = []
    for _ in range(6):
        async with running_app(settings, client_ip=random_ip()) as (_, client):
            codes.append((await sign_in(client, email, "wrong password!")).status_code)
    assert codes == [401] * 5 + [429]


async def test_address_limit_holds_when_the_attacker_rotates_accounts(
    database_settings: Settings,
) -> None:
    settings = limited(database_settings, rate_limit_signin_per_minute=5)
    async with running_app(settings, client_ip=random_ip()) as (_, client):
        codes = [
            (await sign_in(client, unique_email(), "wrong password!")).status_code for _ in range(6)
        ]
    assert codes == [401] * 5 + [429]


async def delete_counters(settings: Settings, rule: RateRule, identifier: str, *parts: int) -> None:
    """Simulate the end of a window (0) or lockout (1) by deleting its Redis key."""
    redis = RedisStore(settings)
    try:
        keys = RateLimiter._keys(rule, identifier)
        await redis.client.delete(*(keys[i] for i in parts))
    finally:
        await redis.close()


async def test_successful_sign_ins_do_not_count(database_settings: Settings) -> None:
    settings = limited(database_settings, rate_limit_signin_per_minute=2)
    email = unique_email()
    async with running_app(settings) as (_, client):
        await register(client, email)
        codes = [(await sign_in(client, email)).status_code for _ in range(8)]
        assert codes == [200] * 8
        assert (await sign_in(client, email, "wrong password!")).status_code == 401
        assert (await sign_in(client, email)).status_code == 200  # still within two failures


async def test_an_attacker_cannot_escalate_the_victims_account_lockout(
    database_settings: Settings,
) -> None:
    """Back-off is per (address, account) and per address; the account itself only has
    the plain one-minute window, so other addresses are never locked out for longer."""
    settings = limited(database_settings, rate_limit_signin_per_minute=5)
    rules = RateRules.from_settings(settings)
    victim = unique_email()
    attacker_ip, owner_ip = random_ip(), random_ip()
    async with running_app(settings, client_ip=owner_ip) as (_, owner):
        await register(owner, victim)
    async with running_app(settings, client_ip=attacker_ip) as (_, attacker):
        for _ in range(5):
            await sign_in(attacker, victim, "wrong password!")
        first = await sign_in(attacker, victim, "wrong password!")
        assert first.status_code == 429
        assert int(first.headers["retry-after"]) <= 60
        # The attacker keeps going: their own address and pair lockouts escalate...
        for lock_index in (1,):
            await delete_counters(settings, rules.signin_ip, attacker_ip, lock_index)
            await delete_counters(
                settings, rules.signin_pair, f"{attacker_ip}|{victim}", lock_index
            )
        for _ in range(5):
            await sign_in(attacker, victim, "wrong password!")
        second = await sign_in(attacker, victim, "wrong password!")
        assert int(second.headers["retry-after"]) > 60
    # ...but the owner, from another address, is held back by the plain window only.
    async with running_app(settings, client_ip=owner_ip) as (_, owner):
        blocked = await sign_in(owner, victim)
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) <= 60
        await delete_counters(settings, rules.signin_account, victim, 0)  # the minute passes
        assert (await sign_in(owner, victim)).status_code == 200


async def test_the_per_address_back_off_still_escalates(database_settings: Settings) -> None:
    settings = limited(database_settings, rate_limit_signin_per_minute=5)
    rules, ip = RateRules.from_settings(settings), random_ip()
    waits = []
    async with running_app(settings, client_ip=ip) as (_, client):
        for _ in range(3):
            for _ in range(5):
                await sign_in(client, unique_email(), "wrong password!")
            blocked = await sign_in(client, unique_email(), "wrong password!")
            waits.append(int(blocked.headers["retry-after"]))
            await delete_counters(settings, rules.signin_ip, ip, 1)
    assert waits == [60, 120, 240]


async def test_a_limited_client_does_not_affect_others(database_settings: Settings) -> None:
    settings = limited(database_settings, rate_limit_signin_per_minute=2)
    async with running_app(settings) as (_, noisy), running_app(settings) as (_, calm):
        for _ in range(3):
            await sign_in(noisy, unique_email(), "wrong password!")
        assert (await sign_in(noisy, unique_email(), "wrong password!")).status_code == 429
        assert (await sign_in(calm, unique_email(), "wrong password!")).status_code == 401


async def test_two_application_instances_share_the_counters(database_settings: Settings) -> None:
    settings, email = limited(database_settings, rate_limit_signin_per_minute=5), unique_email()
    ip = random_ip()
    async with (
        running_app(settings, client_ip=ip) as (_, first),
        running_app(settings, client_ip=ip) as (_, second),
    ):
        codes = []
        for i in range(6):
            client = first if i % 2 == 0 else second
            codes.append((await sign_in(client, email, "wrong password!")).status_code)
    assert codes == [401] * 5 + [429]


async def test_registration_is_limited_per_address(database_settings: Settings) -> None:
    settings = limited(database_settings, rate_limit_registration_per_hour=3)
    async with running_app(settings, client_ip=random_ip()) as (_, client):
        codes = [(await register(client, unique_email())).status_code for _ in range(4)]
        assert codes == [202, 202, 202, 429]
        blocked = await register(client, unique_email())
        assert int(blocked.headers["retry-after"]) > 60  # an hourly window
    async with running_app(settings, client_ip=random_ip()) as (_, other):
        assert (await register(other, unique_email())).status_code == 202


@pytest.fixture
async def clean_user_one_limits(database_settings: Settings) -> AsyncIterator[None]:
    """Identity restarts per test, so user ID 1 recurs: clear its counters before and after."""
    rule = RateRules.from_settings(database_settings).password_change
    redis = RedisStore(database_settings)
    keys = RateLimiter._keys(rule, "user:1")
    await redis.client.delete(*keys)
    yield
    await redis.client.delete(*keys)
    await redis.close()


@pytest.mark.usefixtures("clean_user_one_limits")
async def test_password_change_attempts_are_limited_like_sign_in(
    database_settings: Settings,
) -> None:
    settings, email = limited(database_settings, rate_limit_signin_per_minute=5), unique_email()
    async with running_app(settings) as (_, client):
        await register(client, email)
        await sign_in(client, email)
        body = {"current_password": "wrong password!", "new_password": "a brand new passphrase"}
        codes = [(await client.post(f"{API}/password", json=body)).status_code for _ in range(6)]
    assert codes == [400] * 5 + [429]  # same limit, counted per user


async def test_search_is_limited_per_address_and_only_with_a_query(
    database_settings: Settings,
) -> None:
    settings = limited(database_settings, rate_limit_search_per_minute=3)
    async with running_app(settings) as (_, client):
        codes = [
            (await client.get("/api/v1/search", params={"q": "laptop"})).status_code
            for _ in range(4)
        ]
        assert codes == [200, 200, 200, 429]
        blocked = await client.get("/api/v1/products", params={"q": "laptop"})  # same counter
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        assert (await client.get("/api/v1/products")).status_code == 200  # no q: not limited
        assert (await client.get("/api/v1/categories")).status_code == 200


async def test_visitors_behind_the_storefront_have_separate_search_quotas(
    database_settings: Settings,
) -> None:
    """SEC-01: server-rendered searches arrive from one peer with each visitor's address."""
    settings = limited(database_settings, rate_limit_search_per_minute=3)
    app = create_app(settings, password_hasher=CHEAP_HASHER)
    proxied = ProxyHeadersMiddleware(app, trusted_hosts="172.29.0.10")

    async def codes(peer: str, visitor: str | None, times: int) -> list[int]:
        transport = httpx.ASGITransport(app=proxied, client=(peer, 5000))
        headers = {"X-Forwarded-For": visitor} if visitor else {}
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            url, params = "/api/v1/search", {"q": "laptop"}
            return [
                (await client.get(url, params=params, headers=headers)).status_code
                for _ in range(times)
            ]

    storefront, first, second = "172.29.0.10", random_ip(), random_ip()
    assert await codes(storefront, first, 4) == [200, 200, 200, 429]
    assert await codes(storefront, second, 3) == [200, 200, 200]  # an independent visitor
    assert await codes(storefront, first, 1) == [429]
    # A client that reaches the backend itself cannot pick an address, whoever it names.
    direct = random_ip()
    assert await codes(direct, first, 2) == [200, 200]  # counted as `direct`, not as `first`
    assert await codes(direct, random_ip(), 2) == [200, 429]
    assert await codes(direct, None, 1) == [429]
    # Visitors sharing one public address (NAT) share its quota; an IPv6 /64 is one visitor.
    household = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"
    assert await codes(storefront, f"{household}::1", 2) == [200, 200]
    assert await codes(storefront, f"{household}:aaaa::2", 2) == [200, 429]
    assert await codes(storefront, f"2001:db8:ffff:{secrets.randbelow(65536):x}::1", 1) == [200]
    await app.state.database.dispose()
    await app.state.redis.close()


async def test_limiter_outage_fails_closed_for_authentication(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch, redis_down: RedisDown
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client, "known@example.com")  # sessions still work
        monkeypatch.setattr(RateLimiter, "hit", redis_down)
        registered = await register(client, unique_email())
        signed_in = await sign_in(client, "known@example.com")
    for response in (registered, signed_in):
        assert response.status_code == 503
        assert response.json()["code"] == "service_unavailable"
        assert response.headers["retry-after"] == "5"
    assert "set-cookie" not in signed_in.headers  # nothing was authenticated


async def test_redis_outage_fails_open_for_search_with_a_warning(
    database_settings: Settings, log_capture: LogCapture
) -> None:
    settings = database_settings.model_copy(update={"redis_port": 1})
    async with running_app(settings) as (_, client):
        response = await client.get("/api/v1/search", params={"q": "laptop"})
    assert response.status_code == 200
    warnings = [r for r in log_capture.records if "Search rate limit skipped" in r["event"]]
    assert len(warnings) == 1
    assert warnings[0]["level"] == "WARNING"


@pytest.mark.parametrize("trusted", [True, False])
async def test_forwarded_addresses_are_believed_only_from_trusted_proxies(
    database_settings: Settings, trusted: bool
) -> None:
    """Uvicorn's proxy handling (configured in `app.__main__`) feeds `request.client`."""
    settings = limited(database_settings, rate_limit_signin_per_minute=2)
    app = create_app(settings, password_hasher=CHEAP_HASHER)
    proxied = ProxyHeadersMiddleware(app, trusted_hosts="172.29.0.10")
    peer = "172.29.0.10" if trusted else random_ip()
    transport = httpx.ASGITransport(app=proxied, client=(peer, 5000))
    async with CsrfClient(transport=transport, base_url="http://test") as client:
        codes = []
        for _ in range(3):  # every request claims a different original client
            headers = {"X-Forwarded-For": random_ip()}
            codes.append(
                (await sign_in(client, unique_email(), "wrong password!", headers)).status_code
            )
    await app.state.database.dispose()
    await app.state.redis.close()
    # Trusted peer: each claimed address counts separately. Untrusted: the header is
    # ignored, so all three share the peer's address and the third is limited.
    assert codes == ([401, 401, 401] if trusted else [401, 401, 429])


async def test_hourly_account_cap_bounds_guessing_spread_over_addresses(
    database_settings: Settings,
) -> None:
    """Security review: the plain one-minute window alone allows about 7,200 guesses a
    day from many addresses; the hourly per-account cap bounds that without escalating."""
    settings = limited(
        database_settings,
        rate_limit_signin_per_minute=100,
        rate_limit_signin_account_per_hour=3,
    )
    email = unique_email()
    codes = []
    for _ in range(4):
        async with running_app(settings, client_ip=random_ip()) as (_, client):
            codes.append((await sign_in(client, email, "wrong password!")).status_code)
    assert codes == [401, 401, 401, 429]
    async with running_app(settings, client_ip=random_ip()) as (_, client):
        blocked = await sign_in(client, email, "wrong password!")
    assert blocked.status_code == 429
    assert 60 < int(blocked.headers["retry-after"]) <= 3600  # plain hour, never longer


async def test_successful_sign_ins_do_not_consume_the_hourly_cap(
    database_settings: Settings,
) -> None:
    settings = limited(
        database_settings,
        rate_limit_signin_per_minute=100,
        rate_limit_signin_account_per_hour=2,
    )
    email = unique_email()
    async with running_app(settings, client_ip=random_ip()) as (_, client):
        await register(client, email)
        codes = [(await sign_in(client, email)).status_code for _ in range(4)]
    assert codes == [200] * 4
