"""Assistant limit settings: defaults, environment overrides and invalid values that stop
start-up (NFR-AI-010..017, AC-045)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from app.modules.ai.components import AssistantLimits

MakeSettings = Callable[..., Settings]


def test_defaults_follow_the_prd(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert AssistantLimits.from_settings(settings) == AssistantLimits(
        max_message_chars=2000,
        max_tool_calls=5,
        history_turns=10,
        request_timeout_seconds=30,
        max_output_tokens=800,
    )
    assert settings.ai_conversation_idle_ttl_seconds == 1800  # 30 minutes
    assert settings.ai_conversation_max_age_seconds == 86_400  # 24 hours
    assert settings.rate_limit_assistant_per_session_per_hour == 30


@pytest.mark.parametrize(
    "values",
    [
        {"ai_max_message_chars": 0},
        {"ai_max_message_chars": -1},
        {"ai_max_tool_calls_per_turn": 0},
        {"ai_history_turns": 0},
        {"ai_request_timeout_seconds": 0},
        {"ai_max_output_tokens": 0},
        {"ai_conversation_idle_ttl_seconds": 0},
        {"ai_conversation_idle_ttl_seconds": -5},
        {"ai_conversation_max_age_seconds": 0},
        {"rate_limit_assistant_per_session_per_hour": 0},
        {"ai_conversation_idle_ttl_seconds": 7200, "ai_conversation_max_age_seconds": 3600},
        {"ai_max_output_tokens": 5000, "ai_tokens_per_request": 4000},
        # Streaming (SHOP-071): lifetime, heartbeat and pacing are bounded and coherent.
        {"ai_stream_max_seconds": 0},
        {"ai_stream_max_seconds": 171},  # the frontend proxy and client stop at 180 s
        {"ai_stream_heartbeat_seconds": 0},
        {"ai_stream_heartbeat_seconds": 61},
        {"ai_stream_pacing_ms": -1},
        {"ai_stream_pacing_ms": 1001},
        {"ai_stream_max_seconds": 20, "ai_stream_heartbeat_seconds": 20},
        {"ai_stream_max_seconds": 20, "ai_request_timeout_seconds": 30},
        {"ai_stream_max_per_session": 0},
        {"ai_stream_max_per_ip": 0},
        {"ai_stream_max_per_session": 3, "ai_stream_max_per_ip": 2},
    ],
)
def test_invalid_limits_refuse_to_start(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_invalid_environment_values_refuse_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_CONVERSATION_IDLE_TTL_SECONDS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_environment_overrides_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_CONVERSATION_IDLE_TTL_SECONDS", "600")
    monkeypatch.setenv("AI_CONVERSATION_MAX_AGE_SECONDS", "7200")
    monkeypatch.setenv("AI_MAX_MESSAGE_CHARS", "500")
    settings = Settings(_env_file=None)
    assert settings.ai_conversation_idle_ttl_seconds == 600
    assert settings.ai_conversation_max_age_seconds == 7200
    assert AssistantLimits.from_settings(settings).max_message_chars == 500


def test_the_address_token_budget_default_and_validation(make_settings: MakeSettings) -> None:
    assert make_settings().ai_tokens_per_ip_per_hour == 100_000
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ai_tokens_per_ip_per_hour=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ai_tokens_per_request=4000, ai_tokens_per_ip_per_hour=3999)


def test_streaming_defaults_are_bounded_and_the_flag_is_off(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert (settings.ai_stream_max_seconds, settings.ai_stream_heartbeat_seconds) == (150, 15)
    assert settings.ai_stream_pacing_ms == 20
    assert settings.feature_ai_assistant_streaming is False
    limits = AssistantLimits.from_settings(settings)
    assert (limits.stream_max_seconds, limits.stream_heartbeat_seconds) == (150, 15)
    assert limits.stream_pacing_ms == 20
    assert (limits.stream_max_per_session, limits.stream_max_per_ip) == (2, 4)
