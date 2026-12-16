"""Gatekeeper settings: safe defaults, validation at start-up, no request-driven limits."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.settings import Settings


def test_defaults_deny_everything_and_keep_ai_budgets_ordered(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    assert settings.gatekeeper_providers == {}
    assert settings.ai_tokens_per_request <= settings.ai_tokens_per_session
    assert settings.ai_tokens_per_session <= settings.ai_tokens_per_day


def test_provider_policy_defaults_are_disabled_and_money_is_cents(
    make_settings: Callable[..., Settings],
) -> None:
    policy = make_settings(gatekeeper_providers={"ACME": {}}).gatekeeper_providers["acme"]
    assert policy.enabled is False
    assert policy.external is True
    assert isinstance(policy.cost_per_request_cents, int)


def test_policies_are_parsed_from_json_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "GATEKEEPER_PROVIDERS",
        '{"acme":{"enabled":true,"requests_per_minute":5,"allowed_operations":["Search"],'
        '"fallback":"cached"}}',
    )
    policy = Settings(_env_file=None).gatekeeper_providers["acme"]
    assert (policy.enabled, policy.requests_per_minute) == (True, 5)
    assert policy.allowed_operations == ("search",)


@pytest.mark.parametrize(
    "bad",
    [
        {"gatekeeper_providers": {"bad name!": {}}},
        {"gatekeeper_providers": {"acme": {"requests_per_minute": 0}}},
        {"gatekeeper_providers": {"acme": {"cost_per_request_cents": -1}}},
        {"gatekeeper_providers": {"acme": {"cost_per_request_cents": 1.5}}},
        {"gatekeeper_providers": {"acme": {"unknown_field": 1}}},
        {"gatekeeper_providers": {"acme": {"fallback": "explode"}}},
        {"ai_tokens_per_request": 5000, "ai_tokens_per_session": 4000},
        {"ai_tokens_per_session": 300_000},
        {"ai_budget_fallback": "retry-forever"},
    ],
)
def test_invalid_limits_stop_start_up(
    make_settings: Callable[..., Settings], bad: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**bad)


def test_the_policy_registry_cannot_be_changed_by_callers(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(gatekeeper_providers={"acme": {"enabled": True}})
    with pytest.raises(ValidationError):
        settings.gatekeeper_providers["acme"].requests_per_minute = 10**6  # type: ignore[misc]
    with pytest.raises(ValidationError):
        settings.ai_tokens_per_day = 1  # type: ignore[misc]
