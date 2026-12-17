"""Gatekeeper settings (SHOP-054, FR-PLAT-004, NFR-AI-015, NFR-AI-017, ADR-0003).

Everything is denied by default: a provider needs an explicit policy with `enabled: true`
(and a listing in `INTEGRATION_ENABLED_PROVIDERS`, and the external-sources flag for
external providers). Limits come only from this configuration, never from request input.
Invalid values stop start-up.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings

from app.core.settings_integrations import IntegrationSettings

PROVIDER_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
# Intent, explanation and one regeneration, each with one structured-output retry.
MAX_PROVIDER_CALLS_PER_TURN = 6
DEFAULT_TURN_FACTOR = 3


class FallbackKind(StrEnum):
    """What a caller does when the Gatekeeper denies a call (AC-046)."""

    CACHED = "cached"  # serve previously stored data
    MOCK = "mock"  # use the mock provider
    SKIP = "skip"  # do nothing, the feature is optional
    DEGRADED_MESSAGE = "degraded_message"  # answer without the provider, with a notice


class ProviderKind(StrEnum):
    """Which feature flag gates an external provider (ADR-0020)."""

    PRODUCT_SOURCE = "product_source"  # FEATURE_EXTERNAL_PRODUCT_SOURCES
    LLM = "llm"  # FEATURE_EXTERNAL_LLM


# Real LLM providers: their policy must say `"kind": "llm"` so the product-source flag can
# never enable a paid AI call.
LLM_PROVIDER_NAMES = frozenset({"anthropic"})


class ProviderPolicy(BaseModel):
    """Limits for one outbound provider. A limit of `None` means unlimited."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    external: bool = True  # False only for in-process or mock providers (no external flag needed)
    kind: ProviderKind = ProviderKind.PRODUCT_SOURCE
    requests_per_minute: int | None = Field(default=30, ge=1, le=1_000_000)
    requests_per_hour: int | None = Field(default=500, ge=1, le=10_000_000)
    requests_per_day: int | None = Field(default=5000, ge=1, le=100_000_000)
    max_concurrency: int = Field(default=2, ge=1, le=100)
    cost_per_request_cents: int = Field(default=0, ge=0, le=1_000_000)
    budget_cents_per_day: int | None = Field(default=None, ge=0, le=100_000_000)
    budget_cents_per_month: int | None = Field(default=None, ge=0, le=1_000_000_000)
    allowed_operations: tuple[str, ...] = ()  # empty: every operation of an enabled provider
    fallback: FallbackKind = FallbackKind.SKIP

    @field_validator("allowed_operations", mode="before")
    @classmethod
    def _lower_operations(cls, value: object) -> object:
        if isinstance(value, list | tuple):
            return tuple(str(item).strip().lower() for item in value)
        return value


class GatekeeperSettings(IntegrationSettings, BaseSettings):
    # JSON object `{"provider": {policy fields}}`; empty = every provider denied.
    gatekeeper_providers: dict[str, ProviderPolicy] = Field(default_factory=dict)
    # Seconds before an unreleased concurrency slot expires (recovers from crashes);
    # keep it above HTTP_TOTAL_TIMEOUT_SECONDS.
    gatekeeper_slot_ttl_seconds: int = Field(default=60, ge=5, le=3600)
    # AI token budgets (NFR-AI-015). Conservative defaults; mock providers are the default.
    ai_tokens_per_request: int = Field(default=4_000, ge=1, le=1_000_000)
    ai_tokens_per_session: int = Field(default=20_000, ge=1, le=10_000_000)
    ai_tokens_per_day: int = Field(default=200_000, ge=1, le=1_000_000_000)
    # Tokens one client address (an IPv6 /64 counts as one) may spend per hour, whatever its
    # sessions: rotating guest sessions cannot buy more (SHOP-067).
    ai_tokens_per_ip_per_hour: int = Field(default=100_000, ge=1, le=1_000_000_000)
    # Tokens all provider calls of ONE turn may reserve together (intent, explanation,
    # regeneration and structured retries; SHOP-082). Unset: AI_TOKENS_PER_REQUEST times
    # DEFAULT_TURN_FACTOR. At least one request, at most MAX_PROVIDER_CALLS_PER_TURN requests.
    ai_tokens_per_turn: int | None = Field(default=None, ge=1, le=1_000_000_000)
    ai_budget_fallback: FallbackKind = FallbackKind.DEGRADED_MESSAGE
    # Daily cap for every non-mock provider; 0 (default) denies all real-provider spend and
    # may not exceed AI_TOKENS_PER_DAY (ADR-0020).
    ai_real_provider_tokens_per_day: int = Field(default=0, ge=0, le=1_000_000_000)
    # Estimated daily spending cap of every non-mock provider, integer USD cents; 0 denies all.
    ai_real_provider_cents_per_day: int = Field(default=0, ge=0, le=100_000_000)

    @field_validator("gatekeeper_providers", mode="before")
    @classmethod
    def _normalize_names(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        names = {str(name).strip().lower(): policy for name, policy in value.items()}
        for name in names:
            if not PROVIDER_NAME.fullmatch(name):
                raise ValueError(
                    "GATEKEEPER_PROVIDERS names must be lowercase letters, digits, - _"
                )
        return names

    @model_validator(mode="after")
    def _token_budgets_are_ordered(self) -> GatekeeperSettings:
        if not self.ai_tokens_per_request <= self.ai_tokens_per_session <= self.ai_tokens_per_day:
            raise ValueError("AI token budgets must satisfy request <= session <= day")
        return self

    @model_validator(mode="after")
    def _turn_budget_fits_the_calls_of_a_turn(self) -> GatekeeperSettings:
        turn = self.ai_tokens_per_turn
        if turn is None:
            return self
        if turn < self.ai_tokens_per_request:
            raise ValueError("AI_TOKENS_PER_TURN must be at least AI_TOKENS_PER_REQUEST")
        if turn > self.ai_tokens_per_request * MAX_PROVIDER_CALLS_PER_TURN:
            raise ValueError(
                f"AI_TOKENS_PER_TURN must not exceed AI_TOKENS_PER_REQUEST times "
                f"{MAX_PROVIDER_CALLS_PER_TURN} (the most provider calls one turn can make)"
            )
        return self

    @property
    def effective_tokens_per_turn(self) -> int:
        if self.ai_tokens_per_turn is not None:
            return self.ai_tokens_per_turn
        return self.ai_tokens_per_request * DEFAULT_TURN_FACTOR

    @model_validator(mode="after")
    def _address_budget_fits_a_request(self) -> GatekeeperSettings:
        if self.ai_tokens_per_ip_per_hour < self.ai_tokens_per_request:
            raise ValueError("AI_TOKENS_PER_IP_PER_HOUR must be at least AI_TOKENS_PER_REQUEST")
        return self

    @model_validator(mode="after")
    def _real_budget_within_daily_budget(self) -> GatekeeperSettings:
        if self.ai_real_provider_tokens_per_day > self.ai_tokens_per_day:
            raise ValueError("AI_REAL_PROVIDER_TOKENS_PER_DAY must not exceed AI_TOKENS_PER_DAY")
        return self

    @model_validator(mode="after")
    def _llm_providers_have_llm_kind(self) -> GatekeeperSettings:
        for name in LLM_PROVIDER_NAMES & self.gatekeeper_providers.keys():
            policy = self.gatekeeper_providers[name]
            if policy.kind is not ProviderKind.LLM or not policy.external:
                raise ValueError(
                    f'GATEKEEPER_PROVIDERS "{name}" must have "kind": "llm" and "external": true'
                )
        return self
