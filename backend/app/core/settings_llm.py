"""LLM provider settings and the real-provider start-up checks (ADR-0020, NFR-AI-017).

The deterministic mock is the default. `LLM_PROVIDER=anthropic` is refused at start-up
unless every enabling switch is set; messages name the missing setting, never a value.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings

from app.core.settings_ai import AiSettings

REAL_PROVIDER = "anthropic"
# An exact model ID: lowercase words and dots, no date snapshot suffix and no alias.
MODEL_ID = re.compile(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*")
DATE_SUFFIX = re.compile(r"[-@]\d{8}$|-\d{4}-\d{2}-\d{2}$")


class LlmSettings(AiSettings, BaseSettings):
    llm_provider: Literal["mock", "anthropic"] = "mock"
    llm_model: str = Field(default="claude-opus-5-5", max_length=64)
    llm_api_key: SecretStr = SecretStr("")  # optional; required only for a real provider
    llm_effort: Literal["low", "medium", "high"] = "low"
    ai_request_timeout_seconds: int = Field(default=30, ge=1, le=120)
    ai_max_output_tokens: int = Field(default=800, ge=1, le=64_000)
    # Integer USD cents per million tokens (cache tokens priced as input). 0 until the owner
    # enters the current prices; none are assumed (ADR-0020).
    llm_price_input_cents_per_mtok: int = Field(default=0, ge=0, le=10_000_000)
    llm_price_output_cents_per_mtok: int = Field(default=0, ge=0, le=10_000_000)

    @field_validator("llm_provider", "llm_effort", mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("llm_model")
    @classmethod
    def _exact_model_id(cls, value: str) -> str:
        model = value.strip()
        if not MODEL_ID.fullmatch(model) or DATE_SUFFIX.search(model) or model.endswith("latest"):
            raise ValueError("LLM_MODEL must be an exact model ID without a date suffix or alias")
        return model


def real_provider_problems(
    *,
    provider: str,
    external_llm_enabled: bool,
    api_key: SecretStr,
    listed_providers: list[str],
    policy_enabled: bool,
    real_tokens_per_day: int,
    real_cents_per_day: int,
    price_input_cents: int,
    price_output_cents: int,
    privacy_strict: bool,
) -> list[str]:
    """Missing switches for a real provider (empty for the mock). Never includes values."""
    if provider != REAL_PROVIDER:
        return []
    checks = (
        (external_llm_enabled, "FEATURE_EXTERNAL_LLM=true"),
        (bool(api_key.get_secret_value().strip()), "LLM_API_KEY"),
        (REAL_PROVIDER in listed_providers, f"{REAL_PROVIDER} in INTEGRATION_ENABLED_PROVIDERS"),
        (policy_enabled, f"an enabled {REAL_PROVIDER} entry in GATEKEEPER_PROVIDERS"),
        (real_tokens_per_day > 0, "AI_REAL_PROVIDER_TOKENS_PER_DAY > 0"),
        (real_cents_per_day > 0, "AI_REAL_PROVIDER_CENTS_PER_DAY > 0"),
        (price_input_cents > 0, "LLM_PRICE_INPUT_CENTS_PER_MTOK > 0"),
        (price_output_cents > 0, "LLM_PRICE_OUTPUT_CENTS_PER_MTOK > 0"),
        (privacy_strict, "AI_PRIVACY_STRICT=true"),
    )
    return [name for ok, name in checks if not ok]
