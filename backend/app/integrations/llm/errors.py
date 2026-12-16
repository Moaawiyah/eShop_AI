"""LLM failures on the integration error taxonomy (ARCHITECTURE 4.2, ADR-0020).

Reused unchanged: `RateLimited` (carries `retry_after`), `Unavailable`, `Timeout`,
`AuthenticationFailed`, `ResponseTooLarge`, `SsrfBlocked`. Added here: overload, refusal,
invalid model output and budget denial. Messages never contain prompts, replies or keys.
"""

from __future__ import annotations

from enum import StrEnum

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
from app.integrations.llm.models import LlmUsage


class Charge(StrEnum):
    """How a failed call is accounted for (fail closed: only a call that provably never
    reached the provider is released)."""

    RELEASE = "release"  # never sent: denial, validation, SSRF block, connection refused
    USAGE = "usage"  # a response arrived: settle to its reported usage
    ESTIMATE = "estimate"  # sent, outcome unknown (timeout, cancel, lost): keep the reservation


def charged[E: BaseException](error: E, charge: Charge, usage: LlmUsage | None = None) -> E:
    error.charge = charge  # type: ignore[attr-defined]
    error.usage = usage  # type: ignore[attr-defined]
    return error


def charge_of(error: BaseException) -> tuple[Charge, LlmUsage | None]:
    usage = getattr(error, "usage", None)
    charge = getattr(error, "charge", Charge.ESTIMATE)  # unknown: assume it may have been billed
    if charge is Charge.USAGE and usage is None:
        return Charge.ESTIMATE, None
    return charge, usage


class Overloaded(Unavailable):
    """The provider reports overload (HTTP 529); transient."""


class GenerationRefused(PermanentError):  # noqa: N818 - taxonomy naming
    """The model refused or did not finish normally (`refusal`, `max_tokens`, ...).

    The content of such a reply is never read. `stop_reason` is a short provider code."""

    def __init__(
        self, message: str, *, stop_reason: str, provider: str = "", usage: LlmUsage | None = None
    ) -> None:
        super().__init__(message, provider=provider, operation="generate")
        self.stop_reason = stop_reason
        charged(self, Charge.USAGE if usage else Charge.ESTIMATE, usage)


class InvalidModelOutput(InvalidResponse):
    """The reply failed Pydantic validation, also after the single retry (safe rejection).
    `usage` is the total of every attempt (each was already settled to its own usage)."""

    def __init__(self, message: str, *, usage: LlmUsage | None = None) -> None:
        super().__init__(message)
        self.usage = usage


class BudgetDenied(PolicyDeniedError):  # noqa: N818 - taxonomy naming
    """Gatekeeper refused the call (token, spend, quota or concurrency); zero requests were
    made. `reason`, `retry_after` and `fallback` come from the Gatekeeper decision."""


class LlmConfigurationError(PermanentError):
    """The adapter refuses to start (unsafe environment or settings)."""


__all__ = [
    "AuthenticationFailed",
    "BudgetDenied",
    "Charge",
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
