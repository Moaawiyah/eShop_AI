"""The documented operator recipe enables the fixture source end to end (loopback only).

Needs every switch: the feature flag, the provider list, a Gatekeeper policy, the loopback
host allow-list and opt-in, and the base URL. Removing any one denies with zero requests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from fixture_server import FixtureServer

from app.core.settings import Settings
from app.core.settings_gatekeeper import ProviderPolicy
from app.integrations.errors import PolicyDeniedError, SsrfBlocked
from app.main import create_app

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]


@pytest.fixture
async def server() -> AsyncIterator[FixtureServer]:
    with FixtureServer() as fixture_server:
        yield fixture_server


def operator_settings(base: Settings, server: FixtureServer, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "feature_external_product_sources": True,
        "integration_enabled_providers": ["fixture_source"],
        "integration_allowed_hosts": ["127.0.0.1"],
        "integration_allow_loopback_http": True,
        "external_source_fixture_base_url": server.base_url,
        "external_source_cache_ttl_seconds": 0,
        "gatekeeper_providers": {
            "fixture_source": ProviderPolicy(enabled=True, requests_per_minute=100_000)
        },
    }
    return base.model_copy(update={**values, **overrides})


async def fetch_with(settings: Settings) -> int:
    app = create_app(settings)
    try:
        source = app.state.integrations.external_sources["fixture_source"]
        return len(await source.fetch_products())
    finally:
        await app.state.integrations.http.aclose()


async def test_enabled_fixture_source_serves_products_through_the_gatekeeper(
    database_settings: Settings, live_redis: None, server: FixtureServer
) -> None:
    assert await fetch_with(operator_settings(database_settings, server)) == 5
    assert server.counts["ok"] == 3


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"feature_external_product_sources": False}, "external_sources_disabled"),
        ({"integration_enabled_providers": []}, "provider_disabled"),
        (
            {"gatekeeper_providers": {"fixture_source": ProviderPolicy(enabled=False)}},
            "provider_disabled",
        ),
        ({"gatekeeper_providers": {}}, "provider_unknown"),
    ],
)
async def test_removing_any_switch_denies_with_zero_requests(
    database_settings: Settings,
    live_redis: None,
    server: FixtureServer,
    override: dict[str, Any],
    reason: str,
) -> None:
    with pytest.raises(PolicyDeniedError) as denied:
        await fetch_with(operator_settings(database_settings, server, **override))
    assert denied.value.reason == reason
    assert server.counts.total() == 0


async def test_without_the_loopback_opt_in_the_guard_blocks_before_any_request(
    database_settings: Settings, live_redis: None, server: FixtureServer
) -> None:
    with pytest.raises(SsrfBlocked):
        await fetch_with(
            operator_settings(database_settings, server, integration_allow_loopback_http=False)
        )
    assert server.counts.total() == 0
