"""Composition-root wiring, settings defaults and the adapter registry."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.bootstrap_integrations import Integrations
from app.core.settings import Settings
from app.integrations.errors import PolicyDeniedError, SsrfBlocked
from app.integrations.product_data.csv_json import CsvJsonProductData
from app.integrations.product_data.mock import MockProductData
from app.integrations.registry import build_product_data, build_storage
from app.integrations.storage.local import LocalFileStorage
from app.integrations.storage.memory import MemoryStorage
from app.main import create_app

pytestmark = pytest.mark.anyio


def test_external_calls_are_off_by_default(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    assert settings.integration_enabled_providers == []
    assert settings.integration_allowed_hosts == []
    assert settings.feature_external_product_sources is False
    assert (settings.product_data_adapter, settings.storage_adapter) == ("mock", "memory")


def test_lists_are_parsed_from_comma_separated_text(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(
        integration_enabled_providers="Acme, ,Beta", integration_allowed_hosts="API.Example.com"
    )
    assert settings.integration_enabled_providers == ["acme", "beta"]
    assert settings.integration_allowed_hosts == ["api.example.com"]


@pytest.mark.parametrize(
    "bad", [{"product_data_adapter": "s3"}, {"storage_adapter": "ftp"}, {"http_max_redirects": 50}]
)
def test_invalid_integration_settings_are_rejected(
    make_settings: Callable[..., Settings], bad: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**bad)


def test_registry_selects_adapters_by_configuration(
    make_settings: Callable[..., Settings], tmp_path: Path
) -> None:
    assert isinstance(build_product_data(make_settings()), MockProductData)
    file_source = build_product_data(
        make_settings(product_data_adapter="file", product_data_file_path=str(tmp_path / "p.csv"))
    )
    assert isinstance(file_source, CsvJsonProductData)
    assert isinstance(build_storage(make_settings()), MemoryStorage)
    local = build_storage(make_settings(storage_adapter="local", storage_local_root=str(tmp_path)))
    assert isinstance(local, LocalFileStorage)


async def test_application_builds_one_client_with_everything_denied_and_closes_it(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test"))
    integrations: Integrations = app.state.integrations
    with pytest.raises(PolicyDeniedError) as denied:
        await integrations.http.request("acme", "list", "GET", "https://api.example.com/x")
    assert isinstance(denied.value, SsrfBlocked)  # empty allow-list blocks before the policy
    assert not integrations.http.closed
    async with app.router.lifespan_context(app):
        pass
    assert integrations.http.closed


async def test_default_policy_denies_even_an_allow_listed_host(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test", integration_allowed_hosts="api.example.com"))
    integrations: Integrations = app.state.integrations
    with pytest.raises(PolicyDeniedError) as denied:
        await integrations.http.request("acme", "list", "GET", "https://api.example.com/x")
    assert denied.value.reason == "external_sources_disabled"  # no DNS lookup, no socket
    await integrations.http.aclose()
