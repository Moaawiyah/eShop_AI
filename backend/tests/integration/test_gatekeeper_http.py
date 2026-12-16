"""Gatekeeper behind the shared HTTP client: denials prevent the request (AC-046)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx2
import pytest

from app.core.settings import Settings
from app.core.settings_gatekeeper import FallbackKind
from app.database.redis import RedisStore
from app.integrations.errors import IntegrationError, PolicyDeniedError
from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.platform.gatekeeper import Gatekeeper, apply_fallback
from tests.integration.gatekeeper_support import make_gatekeeper, make_policy, unique_provider
from tests.integrations.support import HOST, URL, fixed_resolver

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


def build_client(gate: Gatekeeper, calls: list[httpx2.Request]) -> HttpClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(200, json={"ok": True})

    return HttpClient(
        transport=httpx2.MockTransport(handler),
        guard=SsrfGuard((HOST,), resolver=fixed_resolver()),
        policy=gate,
        limits=HttpLimits(),
        retry=RetryPolicy(max_attempts=1),
    )


async def test_exhausted_quota_applies_the_fallback_and_makes_no_provider_call(
    redis: RedisStore,
) -> None:
    name, calls = unique_provider(), []
    reasons: list[tuple[str, bool]] = []
    policy = make_policy(requests_per_minute=1, fallback=FallbackKind.CACHED)
    client = build_client(make_gatekeeper(redis, {name: policy}), calls)

    async def fetch() -> str:
        try:
            await client.request(name, "list", "GET", URL)
        except PolicyDeniedError as denied:
            reasons.append((denied.reason, denied.retry_after is not None))
            return await apply_fallback(denied.fallback, {FallbackKind.CACHED: cached})
        return "live"

    async def cached() -> str:
        return "cached"

    assert await fetch() == "live"
    assert len(calls) == 1
    assert await fetch() == "cached"
    assert len(calls) == 1  # the second request never reached the transport
    assert reasons == [("quota_minute_exhausted", True)]
    await client.aclose()


@pytest.mark.parametrize(
    ("providers", "external", "reason"),
    [
        ({}, True, "provider_unknown"),
        ({"acme": make_policy(enabled=False)}, True, "provider_disabled"),
        ({"acme": make_policy()}, False, "external_sources_disabled"),
        ({"acme": make_policy(allowed_operations=("search",))}, True, "operation_not_allowed"),
    ],
)
async def test_denials_stop_the_request_before_any_transport_call(
    redis: RedisStore, providers: dict[str, Any], external: bool, reason: str
) -> None:
    calls: list[httpx2.Request] = []
    gate = make_gatekeeper(redis, providers, external=external)
    client = build_client(gate, calls)
    with pytest.raises(PolicyDeniedError) as denied:
        await client.request("acme", "list", "GET", URL)
    assert denied.value.reason == reason
    assert calls == []
    await client.aclose()


async def test_slot_is_released_when_the_provider_call_fails(redis: RedisStore) -> None:
    name = unique_provider()
    policy = make_policy(max_concurrency=1, requests_per_minute=None)
    gate = make_gatekeeper(redis, {name: policy})

    def broken(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("boom")

    client = HttpClient(
        transport=httpx2.MockTransport(broken),
        guard=SsrfGuard((HOST,), resolver=fixed_resolver()),
        policy=gate,
        limits=HttpLimits(),
        retry=RetryPolicy(max_attempts=1),
    )
    for _ in range(3):  # a leaked slot would turn the second call into a concurrency denial
        with pytest.raises(IntegrationError) as failed:
            await client.request(name, "list", "GET", URL)
        assert not isinstance(failed.value, PolicyDeniedError)  # unavailable, not a denied slot
    await client.aclose()


async def test_application_wires_the_gatekeeper_with_external_calls_off_by_default(
    make_settings: Callable[..., Settings],
) -> None:
    from app.main import create_app

    app = create_app(make_settings(app_env="test"))
    assert isinstance(app.state.gatekeeper, Gatekeeper)
    assert app.state.integrations.policy is app.state.gatekeeper
    decision = await app.state.gatekeeper.check("acme", "list")
    assert (decision.allowed, decision.reason) == (False, "external_sources_disabled")
    assert "signin_ip" in app.state.inbound_limits.describe()
    await app.state.integrations.http.aclose()
