"""Configuration and composition of external sources: off by default, loopback is test-only."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.bootstrap_integrations import Integrations
from app.core.settings import Settings
from app.integrations.errors import PolicyDeniedError
from app.integrations.product_data.external import MemoryResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from app.integrations.registry import build_external_sources
from app.main import create_app
from tests.integrations.support import make_harness

pytestmark = pytest.mark.anyio

LOCAL = {
    "integration_allowed_hosts": "127.0.0.1",
    "integration_allow_loopback_http": True,
    "external_source_fixture_base_url": "http://127.0.0.1:8765",
}
SHARED = {"integration_allow_loopback_http": True, "allowed_origins": "https://shop.example.com"}


def test_defaults_register_no_source_and_allow_no_loopback(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    assert settings.integration_allow_loopback_http is False
    assert settings.external_source_fixture_base_url == ""
    assert settings.feature_external_product_sources is False
    harness = make_harness(lambda r: None)  # type: ignore[arg-type, return-value]
    assert build_external_sources(settings, harness.client, MemoryResponseCache(0)) == {}


def test_a_configured_base_url_builds_only_the_fixture_source(
    make_settings: Callable[..., Settings],
) -> None:
    harness = make_harness(lambda r: None)  # type: ignore[arg-type, return-value]
    sources = build_external_sources(make_settings(**LOCAL), harness.client, MemoryResponseCache(0))
    assert list(sources) == ["fixture_source"]
    assert isinstance(sources["fixture_source"], FixtureProductSource)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (SHARED | {"app_env": "production"}, "LOOPBACK_HTTP must be false"),
        (SHARED | {"app_env": "staging"}, "LOOPBACK_HTTP must be false"),
        (
            {
                "integration_allow_loopback_http": True,
                "integration_allowed_hosts": "127.0.0.1,api.example.com",
            },
            "loopback allowed hosts",
        ),
    ],
)
def test_loopback_http_is_rejected_outside_local_use(
    make_settings: Callable[..., Settings], values: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        make_settings(**values)


def test_loopback_http_is_accepted_for_local_hosts_only(
    make_settings: Callable[..., Settings],
) -> None:
    assert make_settings(**LOCAL, app_env="test").integration_allow_loopback_http is True
    assert make_settings(integration_allow_loopback_http=True).integration_allowed_hosts == []


@pytest.mark.parametrize("bad", [{"external_source_cache_ttl_seconds": -1},
                                 {"external_source_max_pages": 0},
                                 {"external_source_max_response_bytes": 10}])  # fmt: skip
def test_invalid_source_limits_are_rejected(
    make_settings: Callable[..., Settings], bad: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**bad)


async def test_configured_source_stays_denied_while_the_flag_is_off(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test", external_source_cache_ttl_seconds=0, **LOCAL))
    integrations: Integrations = app.state.integrations
    source = integrations.external_sources["fixture_source"]
    with pytest.raises(PolicyDeniedError) as denied:
        await source.fetch_products()
    assert denied.value.reason == "external_sources_disabled"  # before any DNS or socket
    await integrations.http.aclose()


def test_loopback_ports_come_from_the_fixture_url_and_the_setting(
    make_settings: Callable[..., Settings],
) -> None:
    from app.bootstrap_integrations import loopback_ports

    assert loopback_ports(make_settings()) == frozenset()
    fixture = make_settings(**LOCAL)
    assert loopback_ports(fixture) == {8765}
    both = make_settings(**LOCAL, integration_loopback_ports="9001, 9002")
    assert loopback_ports(both) == {8765, 9001, 9002}
    assert loopback_ports(make_settings(external_source_fixture_base_url="http://x:bad")) == set()


@pytest.mark.parametrize("bad", ["0", "70000", "abc"])
def test_invalid_loopback_ports_are_rejected(
    make_settings: Callable[..., Settings], bad: str
) -> None:
    with pytest.raises(ValueError, match=r"ports|valid"):
        make_settings(integration_loopback_ports=bad)


async def test_the_http_client_aborts_streams_at_the_external_source_cap(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test", external_source_max_response_bytes=2048))
    integrations: Integrations = app.state.integrations
    assert integrations.http._limits.max_response_bytes == 2048
    await integrations.http.aclose()
