"""Assistant abuse limits: per session, per client IP (session rotation does not help),
a global ceiling, trusted-proxy-aware addresses and the budget keys (SHOP-067 review fix)."""

from __future__ import annotations

import secrets
from dataclasses import replace

import httpx2 as httpx
import pytest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.settings import Settings
from app.modules.ai.requester import Requester
from app.platform.rate_limit import RateRule
from tests.integration.assistant_support import (
    ask,
    assistant_app,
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


async def test_the_token_budget_key_survives_session_rotation() -> None:
    guest_a = Requester.of("session-1", "198.51.100.7", None)
    guest_b = Requester.of("session-2", "198.51.100.7", None)  # rotated session, same address
    other = Requester.of("session-3", "198.51.100.8", None)
    user_a = Requester.of("session-4", "198.51.100.7", 42)
    user_b = Requester.of("session-5", "198.51.100.99", 42)  # signed in elsewhere, same user
    assert guest_a.budget_key == guest_b.budget_key != other.budget_key
    assert user_a.budget_key == user_b.budget_key != guest_a.budget_key
    for who in (guest_a, user_a):  # hashed: no address, user ID or session in the key
        assert "198.51.100.7" not in who.budget_key
        assert "42" not in who.budget_key
        assert len(who.budget_key) == 32


async def test_the_provider_budget_is_charged_to_the_hashed_key_not_the_session(
    database_settings: Settings,
) -> None:
    seen: list[str | None] = []

    class Spy:
        provider, model = "mock", "spy"

        async def generate_structured(self, schema, system, messages, *, scope, **_):  # type: ignore[no-untyped-def]
            seen.append(scope.session_id)
            raise RuntimeError("stop")

        async def aclose(self) -> None:
            return None

    from tests.integration.assistant_support import use_port

    address = random_ip()
    async with assistant_app(database_settings) as (app, _client, _llm):
        use_port(app, Spy())
        for _ in range(2):  # two guest sessions, one address
            async with second_client(app, address) as fresh:
                await ask(fresh, "a laptop under $1,000")
    assert len(seen) == 2
    assert seen[0] == seen[1]
    assert address not in str(seen)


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
