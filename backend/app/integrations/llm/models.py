"""Typed values exchanged with an LLM provider. Content is never logged."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict


class LlmMessage(BaseModel):
    """One conversation turn. The last turn of a request must be a user turn (no prefill)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class LlmUsage:
    """Token usage of a call. Cache tokens are counted in the budget like input tokens."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def input_total(self) -> int:
        return self.input_tokens + self.cache_creation_input_tokens + self.cache_read_input_tokens

    @property
    def total(self) -> int:
        return self.input_total + self.output_tokens

    def __add__(self, other: LlmUsage) -> LlmUsage:
        return LlmUsage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_creation_input_tokens + other.cache_creation_input_tokens,
            self.cache_read_input_tokens + other.cache_read_input_tokens,
        )


class LlmOutcome(StrEnum):
    OK = "ok"
    RETRIED = "retried_after_invalid_output"  # the first reply was invalid, the second valid


@dataclass(frozen=True, slots=True)
class LlmScope:
    """Whose budget a call is charged to. `session_id` is opaque (hashed in Redis keys)."""

    session_id: str | None = None
    client_key: str | None = None  # opaque, hashed client address for the per-address budget
    turn_id: str | None = None  # opaque random ID of one turn: its calls share a turn budget


@dataclass(frozen=True, slots=True)
class LlmResult[T: BaseModel]:
    value: T
    usage: LlmUsage
    outcome: LlmOutcome
    provider: str
    model: str


@dataclass(frozen=True, slots=True)
class LlmTextResult:
    text: str
    usage: LlmUsage
    outcome: LlmOutcome
    provider: str
    model: str


@dataclass(frozen=True, slots=True)
class LlmRequest:
    """What a provider receives for one call; `schema` is None for plain text."""

    system: str
    messages: tuple[LlmMessage, ...]
    max_output_tokens: int
    timeout: float
    schema: type[BaseModel] | None = None


@dataclass(frozen=True, slots=True)
class RawCompletion:
    """A provider's unvalidated answer (text) and its usage."""

    text: str
    usage: LlmUsage
