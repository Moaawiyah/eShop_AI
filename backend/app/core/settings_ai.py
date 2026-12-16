"""Assistant request limits (PRD 10.6, NFR-AI-012..017, SHOP-065).

Defaults follow the PRD; every value is validated at start-up (0 or negative stops it).
The token budgets live in `settings_gatekeeper`, the provider selection in `settings_llm`.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings


class AiSettings(BaseSettings):
    ai_max_message_chars: int = Field(default=2000, ge=1, le=20_000)
    ai_max_tool_calls_per_turn: int = Field(default=5, ge=1, le=50)
    ai_history_turns: int = Field(default=10, ge=1, le=100)
