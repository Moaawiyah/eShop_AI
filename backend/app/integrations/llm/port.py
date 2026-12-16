"""The LLM port (ADR-0020): what consumers and providers depend on.

`LlmPort` is the only interface the assistant uses. It returns validated Pydantic models or
text plus usage; failures are `integrations.errors` subclasses (see `llm.errors`). The model
has no tool authority: no tool definitions, forced tool choice or prefill exist in this API.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel

from app.integrations.llm.models import (
    LlmMessage,
    LlmRequest,
    LlmResult,
    LlmScope,
    LlmTextResult,
    RawCompletion,
)


class LlmPort(Protocol):
    provider: str
    model: str

    async def generate_structured[T: BaseModel](
        self,
        schema: type[T],
        system: str,
        messages: Sequence[LlmMessage],
        *,
        max_output_tokens: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout
        scope: LlmScope,
    ) -> LlmResult[T]:
        """A reply validated against `schema`; one retry for invalid output, then
        `InvalidModelOutput`. Raises `BudgetDenied` before any provider call when refused."""
        ...

    async def generate_text(
        self,
        system: str,
        messages: Sequence[LlmMessage],
        *,
        max_output_tokens: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout
        scope: LlmScope,
    ) -> LlmTextResult: ...

    async def aclose(self) -> None: ...


class LlmProvider(Protocol):
    """One raw model call. `is_real` providers (network, paid) get the full Gatekeeper
    treatment (outbound check plus tokens and cents); the mock only uses the token budgets."""

    name: str
    model: str
    is_real: bool

    async def complete(self, request: LlmRequest) -> RawCompletion: ...

    async def aclose(self) -> None: ...
