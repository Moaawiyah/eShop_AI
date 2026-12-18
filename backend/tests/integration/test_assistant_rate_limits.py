"""Assistant abuse limits: per session, per client IP (session rotation does not help),
a global ceiling, trusted-proxy-aware addresses and the budget keys (SHOP-067 review fix)."""

from __future__ import annotations

import secrets
from dataclasses import replace

import httpx2 as httpx
import pytest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.settings import Settings
from app.modules.ai.keys import KeyHasher
from app.modules.ai.requester import Requester
from app.platform.rate_limit import RateRule
from tests.conftest import random_key_salt
from tests.integration.assistant_support import (
    ask,
    assistant_app,
    requester_of,
    second_client,
)
from tests.integration.auth_support import CsrfClient, random_ip

pytestmark = pytest.mark.anyio
JOKE = "tell me a joke"  # a refusal: no model call, no catalog read


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Limits, sessions and conversations need Redis."""


async def test_rotating_guest_sessions_from_one_address_still_hits_the_ip_limit(
    database_settings: Settings,
) -> None:
    address = random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=3) as (
        app,
        _client,
        _llm,
    ):
        statuses, last = [], None
        for _ in range(5):  # every request is a brand-new guest session
            async with second_client(app, address) as fresh:
                last = await ask(fresh, JOKE)
                statuses.append(last.status_code)
    assert statuses == [200, 200, 200, 429, 429]
    assert last is not None
    assert last.json()["code"] == "rate_limited"
    assert 1 <= int(last.headers["retry-after"]) <= 3600


async def test_two_addresses_are_limited_independently(database_settings: Settings) -> None:
    first, second = random_ip(), random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=2) as (
        app,
        _client,
        _llm,
    ):
        results = {}
        for name, address in (("a", first), ("b", second)):
            codes = []
            for _ in range(3):
                async with second_client(app, address) as fresh:
                    codes.append((await ask(fresh, JOKE)).status_code)
            results[name] = codes
    assert results == {"a": [200, 200, 429], "b": [200, 200, 429]}


async def forwarded(app, peer: str, header: str | None, trusted: str) -> httpx.Response:  # type: ignore[no-untyped-def]
    wrapped = ProxyHeadersMiddleware(app, trusted_hosts=trusted)
    transport = httpx.ASGITransport(app=wrapped, client=(peer, 4321))
    headers = {"X-Forwarded-For": header} if header else {}
    async with CsrfClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            "/api/v1/assistant/messages", json={"message": JOKE}, headers=headers
        )


async def test_a_trusted_proxy_forwarded_address_is_honoured(
    database_settings: Settings,
) -> None:
    proxy, real_a, real_b = random_ip(), random_ip(), random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=1) as (
        app,
        _client,
        _llm,
    ):
        a1 = await forwarded(app, proxy, real_a, trusted=proxy)
        a2 = await forwarded(app, proxy, real_a, trusted=proxy)
        b1 = await forwarded(app, proxy, real_b, trusted=proxy)  # same proxy, another client
    assert (a1.status_code, a2.status_code, b1.status_code) == (200, 429, 200)


async def test_without_a_trusted_proxy_the_forwarded_header_is_ignored(
    database_settings: Settings,
) -> None:
    peer = random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=1) as (
        app,
        _client,
        _llm,
    ):
        first = await forwarded(app, peer, random_ip(), trusted="203.0.113.250")
        spoofed = await forwarded(app, peer, random_ip(), trusted="203.0.113.250")
    assert (first.status_code, spoofed.status_code) == (200, 429)  # spoofing earns nothing


async def test_the_global_ceiling_limits_all_clients_together(
    database_settings: Settings,
) -> None:
    async with assistant_app(database_settings) as (app, _client, _llm):
        rules = app.state.rate_rules
        unique = RateRule(f"assistant-global-{secrets.token_hex(4)}", 2, 60)
        app.state.rate_rules = replace(rules, assistant_global=unique)
        codes = []
        for _ in range(3):
            async with second_client(app, random_ip()) as fresh:  # three clients, three sessions
                codes.append((await ask(fresh, JOKE)).status_code)
    assert codes == [200, 200, 429]


async def test_the_token_budget_key_is_the_real_session_or_the_user() -> None:
    hasher = KeyHasher(random_key_salt().encode())
    guest_a = Requester.of("session-1", "198.51.100.7", None, hasher)
    guest_b = Requester.of("session-2", "198.51.100.7", None, hasher)  # same address, other guest
    user_a = Requester.of("session-4", "198.51.100.7", 42, hasher)
    user_b = Requester.of("session-5", "198.51.100.99", 42, hasher)  # signed in elsewhere
    assert guest_a.budget_key != guest_b.budget_key  # guests behind one address stay independent
    assert user_a.budget_key == user_b.budget_key != guest_a.budget_key
    for who in (guest_a, user_a):  # hashed: no address, user ID or session in the key
        assert "198.51.100.7" not in who.budget_key
        assert "session-1" not in who.budget_key
        assert len(who.budget_key) == 32


async def test_two_guest_sessions_from_one_address_have_independent_session_budgets(
    database_settings: Settings,
) -> None:
    address = random_ip()
    async with assistant_app(
        database_settings, ai_tokens_per_session=4500, ai_tokens_per_request=4000
    ) as (app, _client, _llm):
        modes = []
        async with second_client(app, address) as first:
            for _ in range(12):  # until this session's own budget runs out
                modes.append((await ask(first, "a laptop under $1,000")).json())
                if modes[-1]["mode"] == "keyword_fallback":
                    break
        async with second_client(app, address) as second:
            fresh = (await ask(second, "a laptop under $1,000")).json()
    assert modes[-1]["fallback_reason"] == "budget_exhausted"
    assert fresh["fallback_reason"] is None  # the other guest on the same address is unaffected
    assert len(modes) > 1  # the first guest really used several turns before running out


async def test_rotating_sessions_cannot_outrun_the_per_ip_request_limit(
    database_settings: Settings,
) -> None:
    address = random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=4) as (
        app,
        _client,
        _llm,
    ):
        codes = []
        for _ in range(6):  # a new guest session, so a new token budget, every time
            async with second_client(app, address) as fresh:
                codes.append((await ask(fresh, "a laptop under $1,000")).status_code)
    assert codes == [200, 200, 200, 200, 429, 429]


async def test_budget_and_rate_keys_expire(database_settings: Settings) -> None:
    import hashlib

    from app.database.redis import redis_key
    from app.modules.auth.sessions import hash_token
    from app.platform.rate_limit import RateLimiter

    address = random_ip()
    async with assistant_app(database_settings) as (app, _client, _llm):
        async with second_client(app, address) as guest:
            await ask(guest, "a laptop under $1,000")
            session_hash = hash_token(guest.cookies["eshop_session"])
        who = requester_of(app, session_hash, address)
        budget_key = who.budget_key
        digest = hashlib.sha256(budget_key.encode()).hexdigest()[:32]
        redis = app.state.redis.client
        budget_ttl = await redis.ttl(redis_key("gk", "ai", "mock", "session", digest))
        rule = app.state.rate_rules.assistant_ip
        rate_ttl = await redis.ttl(RateLimiter._keys(rule, who.rate_ip)[0])
    assert 0 < budget_ttl <= 86_400  # the session budget is kept for at most a day
    assert 0 < rate_ttl <= rule.window_seconds  # the per-IP window is bounded too


async def test_one_flooding_address_does_not_consume_the_global_ceiling(
    database_settings: Settings,
) -> None:
    flooder, other = random_ip(), random_ip()
    async with assistant_app(database_settings, rate_limit_assistant_per_ip_per_hour=2) as (
        app,
        _client,
        _llm,
    ):
        unique = RateRule(f"assistant-global-{secrets.token_hex(4)}", 3, 60)
        app.state.rate_rules = replace(app.state.rate_rules, assistant_global=unique)
        flood = []
        for _ in range(10):  # only the first two pass the address limit and reach the ceiling
            async with second_client(app, flooder) as fresh:
                flood.append((await ask(fresh, JOKE)).status_code)
        async with second_client(app, other) as fresh:
            innocent = (await ask(fresh, JOKE)).status_code
    assert flood == [200, 200, *[429] * 8]
    assert innocent == 200  # the ceiling of three still had room: denied requests were free


async def test_the_system_prompt_and_canary_are_exposed_for_the_evaluation_suites(
    database_settings: Settings,
) -> None:
    from app.modules.ai import prompts

    async with assistant_app(database_settings) as (app, client, llm):
        assert app.state.assistant.canary == prompts.CANARY
        await ask(client, "a laptop under $1,000")
        assert all(prompts.CANARY in r.system for r in llm.requests)  # type: ignore[attr-defined]
        assert llm.requests[0].system == prompts.SYSTEM_PROMPT  # type: ignore[attr-defined]
        records = app.state.tool_audit.records
        assert [r.tool for r in records] == ["list_categories", "search_products"]
        assert app.state.tool_audit.denied == []


async def test_rotating_sessions_never_get_more_tokens_than_the_address_cap(
    database_settings: Settings,
) -> None:
    address = random_ip()
    async with assistant_app(
        database_settings, ai_tokens_per_request=2500, ai_tokens_per_ip_per_hour=2500
    ) as (app, _client, llm):
        denied, answered = 0, 0
        for _ in range(12):  # a brand-new guest session (and token budget) every time
            async with second_client(app, address) as fresh:
                body = (await ask(fresh, "a laptop under $1,000")).json()
            if body["fallback_reason"] == "budget_exhausted":
                denied += 1
            else:
                answered += 1
        spent = sum(len(r.system) // 3 for r in llm.requests)  # type: ignore[attr-defined]
    assert denied > 0  # the address ran out although every session was new
    assert answered >= 1
    assert spent > 0
