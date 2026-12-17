"""Assistant request limits (PRD 10.6, NFR-AI-012..017, SHOP-065, SHOP-067).

Defaults follow the PRD; every value is validated at start-up (0 or negative stops it).
The token budgets live in `settings_gatekeeper`, the provider selection in `settings_llm`.
"""

from __future__ import annotations

import re

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings

MIN_KEY_SALT_BITS = 256  # 32 bytes of entropy
MIN_KEY_SALT_DISTINCT = 12
HEX_ONLY = re.compile(r"[0-9a-fA-F]+")


def key_salt_problem(value: str) -> str | None:
    """Why `AI_KEY_SALT` is too weak, or None. A conservative entropy bound: 4 bits per
    character for hex, 6 for any other alphabet (base64 and base64url carry exactly 6); at
    least 256 bits are required, so `openssl rand -hex 32`, `openssl rand -base64 32` and
    `secrets.token_urlsafe(48)` pass and a short, repetitive or hex string of 16 bytes does
    not. Never includes the value."""
    if value != value.strip() or not value.isascii() or not value.isprintable():
        return "must be printable ASCII without surrounding whitespace"
    bits = len(value) * (4 if HEX_ONLY.fullmatch(value) else 6)
    if bits < MIN_KEY_SALT_BITS or len(set(value)) < MIN_KEY_SALT_DISTINCT:
        return "must carry at least 32 random bytes (for example 64 hex characters)"
    return None


class AiSettings(BaseSettings):
    ai_max_message_chars: int = Field(default=2000, ge=1, le=20_000)
    ai_max_tool_calls_per_turn: int = Field(default=5, ge=1, le=50)
    ai_history_turns: int = Field(default=10, ge=1, le=100)
    # Conversation state in Redis (ADR-0022): idle expiry and an absolute cap from creation.
    ai_conversation_idle_ttl_seconds: int = Field(default=1800, ge=60, le=86_400)
    ai_conversation_max_age_seconds: int = Field(default=86_400, ge=300, le=604_800)

    # Streaming (SHOP-071, ADR-0022 section 5): hard lifetime of one stream, keep-alive interval
    # and the pause between streamed events (presentation only; 0 disables it).
    # Below the 180 s limit of the frontend proxy and client, which would otherwise cut it first.
    ai_stream_max_seconds: int = Field(default=150, ge=10, le=170)
    ai_stream_heartbeat_seconds: int = Field(default=15, ge=1, le=60)
    ai_stream_pacing_ms: int = Field(default=20, ge=0, le=1000)
    # Open streams at once (each holds a database connection while its turn runs).
    ai_stream_max_per_session: int = Field(default=2, ge=1, le=20)
    ai_stream_max_per_ip: int = Field(default=4, ge=1, le=100)

    # Secret for the HMAC that derives every assistant identity key (budget, rate limit,
    # stream slot and conversation keys; SHOP-082). Empty is allowed only where the settings
    # validator permits it (test, or development with the assistant off): a per-process random
    # key is used then. Generate one: python3 -c "import secrets; print(secrets.token_urlsafe(48))"
    ai_key_salt: SecretStr = SecretStr("")
    # Real providers need this on (SHOP-082, NFR-AI-003): residual personal-data signals in a
    # message stop it from being sent to the model.
    ai_privacy_strict: bool = False
    # Redis down: at most this many keyword searches at once per process, a token bucket for
    # the rate, and a fast 503 above either (the database must not take the whole load).
    ai_degraded_max_concurrency: int = Field(default=4, ge=1, le=64)
    ai_degraded_rate_per_second: int = Field(default=10, ge=1, le=1000)
    ai_degraded_burst: int = Field(default=20, ge=1, le=1000)
    ai_degraded_per_ip_per_minute: int = Field(default=12, ge=1, le=10_000)

    @field_validator("ai_key_salt")
    @classmethod
    def _salt_is_strong(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        problem = key_salt_problem(raw) if raw else None
        if problem:
            raise ValueError(f"AI_KEY_SALT {problem}")
        return value

    @model_validator(mode="after")
    def _heartbeat_within_stream_lifetime(self) -> AiSettings:
        if self.ai_stream_heartbeat_seconds >= self.ai_stream_max_seconds:
            raise ValueError("AI_STREAM_HEARTBEAT_SECONDS must be below AI_STREAM_MAX_SECONDS")
        return self

    @model_validator(mode="after")
    def _address_cap_covers_one_session(self) -> AiSettings:
        if self.ai_stream_max_per_ip < self.ai_stream_max_per_session:
            raise ValueError("AI_STREAM_MAX_PER_IP must be at least AI_STREAM_MAX_PER_SESSION")
        return self

    @model_validator(mode="after")
    def _idle_ttl_within_max_age(self) -> AiSettings:
        if self.ai_conversation_idle_ttl_seconds > self.ai_conversation_max_age_seconds:
            raise ValueError(
                "AI_CONVERSATION_IDLE_TTL_SECONDS must not exceed AI_CONVERSATION_MAX_AGE_SECONDS"
            )
        return self
