"""Assistant request limits (PRD 10.6, NFR-AI-012..017, SHOP-065, SHOP-067).

Defaults follow the PRD; every value is validated at start-up (0 or negative stops it).
The token budgets live in `settings_gatekeeper`, the provider selection in `settings_llm`.
"""

from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class AiSettings(BaseSettings):
    ai_max_message_chars: int = Field(default=2000, ge=1, le=20_000)
    ai_max_tool_calls_per_turn: int = Field(default=5, ge=1, le=50)
    ai_history_turns: int = Field(default=10, ge=1, le=100)
    # Conversation state in Redis (ADR-0022): idle expiry and an absolute cap from creation.
    ai_conversation_idle_ttl_seconds: int = Field(default=1800, ge=60, le=86_400)
    ai_conversation_max_age_seconds: int = Field(default=86_400, ge=300, le=604_800)

    @model_validator(mode="after")
    def _idle_ttl_within_max_age(self) -> AiSettings:
        if self.ai_conversation_idle_ttl_seconds > self.ai_conversation_max_age_seconds:
            raise ValueError(
                "AI_CONVERSATION_IDLE_TTL_SECONDS must not exceed AI_CONVERSATION_MAX_AGE_SECONDS"
            )
        return self
