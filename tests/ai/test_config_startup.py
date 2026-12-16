"""AC-045 (configuration part): invalid AI settings stop start-up, defaults match the PRD."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.settings import Settings, get_settings

pytestmark = pytest.mark.anyio

DEFAULTS = {
    "ai_max_message_chars": 2000,
    "ai_max_tool_calls_per_turn": 5,
    "ai_request_timeout_seconds": 30,
    "ai_max_output_tokens": 800,
    "ai_history_turns": 10,
    "rate_limit_assistant_per_session_per_hour": 30,
    "llm_provider": "mock",
}
INVALID_ENV = [
    ("AI_MAX_MESSAGE_CHARS", "0"),
    ("AI_MAX_MESSAGE_CHARS", "-5"),
    ("AI_MAX_TOOL_CALLS_PER_TURN", "0"),
    ("AI_HISTORY_TURNS", "0"),
    ("AI_REQUEST_TIMEOUT_SECONDS", "0"),
    ("AI_MAX_OUTPUT_TOKENS", "0"),
    ("AI_MAX_OUTPUT_TOKENS", "-1"),
    ("AI_TOKENS_PER_REQUEST", "0"),
    ("AI_TOKENS_PER_DAY", "-1"),
    ("RATE_LIMIT_ASSISTANT_PER_SESSION_PER_HOUR", "0"),
    ("LLM_PROVIDER", "unknown-provider"),
    ("LLM_MODEL", "claude-opus-latest"),
]


def test_default_limits_match_the_prd() -> None:
    settings = Settings(_env_file=None)
    assert {name: getattr(settings, name) for name in DEFAULTS} == DEFAULTS
    assert settings.ai_tokens_per_request <= settings.ai_tokens_per_session
    assert settings.ai_tokens_per_session <= settings.ai_tokens_per_day


@pytest.mark.parametrize(("name", "value"), INVALID_ENV)
def test_an_invalid_environment_value_stops_start_up(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        get_settings()


@pytest.mark.parametrize(
    "values",
    [
        {"ai_tokens_per_request": 5000, "ai_tokens_per_session": 4000},  # request > session
        {"ai_tokens_per_session": 30_000, "ai_tokens_per_day": 20_000},  # session > day
        {"ai_max_output_tokens": 4_001},  # output cap above the per-request budget
    ],
)
def test_inconsistent_budgets_stop_start_up(values: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_a_half_enabled_real_provider_stops_start_up() -> None:
    with pytest.raises(ValidationError, match="requires"):
        Settings(_env_file=None, llm_provider="anthropic")


def test_a_valid_changed_value_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_MAX_MESSAGE_CHARS", "3000")
    assert get_settings().ai_max_message_chars == 3000
