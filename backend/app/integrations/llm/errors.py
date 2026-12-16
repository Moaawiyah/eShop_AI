"""LLM failures on the integration error taxonomy (ARCHITECTURE 4.2, ADR-0020).

Reused unchanged: `RateLimited` (carries `retry_after`), `Unavailable`, `Timeout`,
`AuthenticationFailed`, `ResponseTooLarge`, `SsrfBlocked`. Added here: overload, refusal,
invalid model output and budget denial. Messages never contain prompts, replies or keys.
"""

from __future__ import annotations

from app.integrations.errors import (
    AuthenticationFailed,
    IntegrationError,
    InvalidResponse,
    PermanentError,
    PolicyDeniedError,
    RateLimited,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
    Unavailable,
)


class Overloaded(Unavailable):
    """The provider reports overload (HTTP 529); transient."""


class GenerationRefused(PermanentError):  # noqa: N818 - taxonomy naming
    """The model refused or did not finish normally (`refusal`, `max_tokens`, ...).

    The content of such a reply is never read. `stop_reason` is a short provider code."""

    def __init__(self, message: str, *, stop_reason: str, provider: str = "") -> None:
        super().__init__(message, provider=provider, operation="generate")
        self.stop_reason = stop_reason


class InvalidModelOutput(InvalidResponse):
    """The reply failed Pydantic validation, also after the single retry (safe rejection)."""


class BudgetDenied(PolicyDeniedError):  # noqa: N818 - taxonomy naming
    """Gatekeeper refused the call (token, spend, quota or concurrency); zero requests were
    made. `reason`, `retry_after` and `fallback` come from the Gatekeeper decision."""


class LlmConfigurationError(PermanentError):
    """The adapter refuses to start (unsafe environment or settings)."""


__all__ = [
    "AuthenticationFailed",
    "BudgetDenied",
    "GenerationRefused",
    "IntegrationError",
    "InvalidModelOutput",
    "LlmConfigurationError",
    "Overloaded",
    "RateLimited",
    "ResponseTooLarge",
    "SsrfBlocked",
    "Timeout",
    "Unavailable",
]
