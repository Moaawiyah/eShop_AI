"""LLM and assistant settings: safe defaults and start-up validation (NFR-AI-017, ADR-0020)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import Settings

MakeSettings = Callable[..., Settings]
SECRET = "sk-test-placeholder-value-not-a-secret"


def real_provider(**overrides: Any) -> dict[str, Any]:
    """Every switch a real provider needs (placeholder key; nothing is ever called)."""
    values: dict[str, Any] = {
        "llm_provider": "anthropic",
        "feature_external_llm": True,
        "llm_api_key": SECRET,
        "integration_enabled_providers": ["anthropic"],
        "gatekeeper_providers": {"anthropic": {"enabled": True, "kind": "llm"}},
        "ai_real_provider_tokens_per_day": 100_000,
        "ai_real_provider_cents_per_day": 500,
        "llm_price_input_cents_per_mtok": 500,
        "llm_price_output_cents_per_mtok": 2500,
        "ai_privacy_strict": True,
    }
    values.update(overrides)
    return values


def test_defaults_use_the_mock_and_keep_everything_real_off(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.llm_provider == "mock"
    assert settings.llm_model == "claude-opus-5-5"
    assert settings.llm_effort == "low"
    assert settings.llm_api_key.get_secret_value() == ""
    assert settings.feature_external_llm is False
    assert settings.ai_real_provider_tokens_per_day == 0
    assert settings.ai_real_provider_cents_per_day == 0
    assert (settings.llm_price_input_cents_per_mtok, settings.llm_price_output_cents_per_mtok) == (
        0,
        0,
    )
    assert settings.rate_limit_assistant_per_session_per_hour == 30


def test_limit_defaults_follow_the_prd(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.ai_max_message_chars == 2000
    assert settings.ai_max_tool_calls_per_turn == 5
    assert settings.ai_history_turns == 10
    assert settings.ai_request_timeout_seconds == 30
    assert settings.ai_max_output_tokens == 800


def test_environment_overrides_are_read(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_EFFORT", "HIGH")
    monkeypatch.setenv("AI_MAX_MESSAGE_CHARS", "500")
    monkeypatch.setenv("FEATURE_EXTERNAL_LLM", "false")
    settings = make_settings()
    assert (settings.llm_effort, settings.ai_max_message_chars) == ("high", 500)


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-sonnet-5-5", "model.v2-1"])
def test_exact_model_ids_are_accepted(make_settings: MakeSettings, model: str) -> None:
    assert make_settings(llm_model=model).llm_model == model


@pytest.mark.parametrize(
    "model",
    ["", "claude-opus-5-5-20261201", "claude-opus-5-5@20261201", "claude-3-2026-12-01",
     "claude-opus-latest", "Claude Opus", "claude/opus", "-x", "a" * 65],
)  # fmt: skip
def test_model_ids_with_date_suffix_alias_or_bad_shape_are_rejected(
    make_settings: MakeSettings, model: str
) -> None:
    with pytest.raises(ValidationError):
        make_settings(llm_model=model)


@pytest.mark.parametrize(
    "bad",
    [
        {"llm_provider": "openai"},
        {"llm_effort": "max"},
        {"ai_max_message_chars": 0},
        {"ai_max_message_chars": -5},
        {"ai_max_tool_calls_per_turn": 0},
        {"ai_history_turns": 0},
        {"ai_request_timeout_seconds": 0},
        {"ai_max_output_tokens": 0},
        {"ai_max_output_tokens": 4001},  # above AI_TOKENS_PER_REQUEST (4000)
        {"rate_limit_assistant_per_session_per_hour": 0},
        {"ai_tokens_per_request": 0},
        {"ai_tokens_per_request": 5000, "ai_tokens_per_session": 4000},
        {"ai_tokens_per_session": 300_000},  # above the daily budget
        {"ai_real_provider_tokens_per_day": -1},
        {"ai_real_provider_cents_per_day": -1},
        {"llm_price_input_cents_per_mtok": -1},
        {"llm_price_output_cents_per_mtok": 1.5},
        {"ai_real_provider_tokens_per_day": 200_001},  # above AI_TOKENS_PER_DAY
    ],
)
def test_invalid_limits_stop_start_up(make_settings: MakeSettings, bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**bad)


def test_a_fully_enabled_real_provider_is_accepted(make_settings: MakeSettings) -> None:
    settings = make_settings(**real_provider())
    assert settings.llm_provider == "anthropic"
    assert settings.llm_api_key.get_secret_value() == SECRET


@pytest.mark.parametrize(
    ("override", "missing"),
    [
        ({"feature_external_llm": False}, "FEATURE_EXTERNAL_LLM"),
        ({"llm_api_key": ""}, "LLM_API_KEY"),
        ({"llm_api_key": "   "}, "LLM_API_KEY"),
        ({"integration_enabled_providers": []}, "INTEGRATION_ENABLED_PROVIDERS"),
        ({"integration_enabled_providers": ["acme"]}, "INTEGRATION_ENABLED_PROVIDERS"),
        ({"gatekeeper_providers": {}}, "GATEKEEPER_PROVIDERS"),
        (
            {"gatekeeper_providers": {"anthropic": {"enabled": False, "kind": "llm"}}},
            "GATEKEEPER_PROVIDERS",
        ),
        ({"ai_real_provider_tokens_per_day": 0}, "AI_REAL_PROVIDER_TOKENS_PER_DAY"),
        ({"ai_real_provider_cents_per_day": 0}, "AI_REAL_PROVIDER_CENTS_PER_DAY"),
        ({"llm_price_input_cents_per_mtok": 0}, "LLM_PRICE_INPUT_CENTS_PER_MTOK"),
        ({"llm_price_output_cents_per_mtok": 0}, "LLM_PRICE_OUTPUT_CENTS_PER_MTOK"),
        ({"ai_privacy_strict": False}, "AI_PRIVACY_STRICT=true"),
    ],
)
def test_real_provider_without_every_switch_stops_start_up_without_printing_the_key(
    make_settings: MakeSettings, override: dict[str, Any], missing: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        make_settings(**real_provider(**override))
    text = str(caught.value)
    assert "LLM_PROVIDER=anthropic requires" in text
    assert missing in text
    assert SECRET not in text


def test_all_missing_switches_are_listed_together(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError) as caught:
        make_settings(llm_provider="anthropic")
    text = str(caught.value)
    for name in ("FEATURE_EXTERNAL_LLM", "LLM_API_KEY", "AI_REAL_PROVIDER_TOKENS_PER_DAY"):
        assert name in text


def test_the_mock_provider_ignores_a_stray_key_and_flag(make_settings: MakeSettings) -> None:
    settings = make_settings(llm_api_key=SECRET, feature_external_llm=True)
    assert settings.llm_provider == "mock"
    assert SECRET not in repr(settings)  # SecretStr keeps the key out of repr and logs


@pytest.mark.parametrize(
    "policy",
    [{"enabled": True}, {"enabled": True, "kind": "llm", "external": False}],
)
def test_the_anthropic_policy_must_be_an_external_llm_policy(
    make_settings: MakeSettings, policy: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError, match="kind"):
        make_settings(gatekeeper_providers={"anthropic": policy})


def test_the_environment_json_policy_carries_the_llm_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GATEKEEPER_PROVIDERS", '{"anthropic":{"enabled":true,"kind":"llm"}}')
    policy = Settings(_env_file=None).gatekeeper_providers["anthropic"]
    assert policy.kind.value == "llm"
