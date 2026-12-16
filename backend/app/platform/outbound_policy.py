"""Outbound-call policy contract (FR-PLAT-004, ADR-0003).

The protocol lives in the platform layer, below `app.integrations`, so that the
Gatekeeper (SHOP-054, also a platform component) can implement it without
importing the integration layer, and the shared HTTP client can depend on it
without importing the Gatekeeper. The client calls `check` before every
outbound request and `record` after it; a denial means no request is made.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Decision:
    """Outcome of a policy check. `reason` is a short machine-readable code."""

    allowed: bool
    reason: str = "allowed"
    retry_after_seconds: float | None = None
    fallback: str | None = None
    slot: str | None = None  # concurrency slot token to hand back to `record`

    @classmethod
    def allow(cls, slot: str | None = None) -> Decision:
        return cls(allowed=True, slot=slot)

    @classmethod
    def deny(
        cls, reason: str, *, retry_after_seconds: float | None = None, fallback: str | None = None
    ) -> Decision:
        return cls(False, reason, retry_after_seconds, fallback)


class OutboundPolicy(Protocol):
    """Decides whether one outbound provider call may be made, and records its usage."""

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision: ...

    async def record(
        self,
        provider: str,
        operation: str,
        cost: int,
        *,
        success: bool,
        slot: str | None = None,
    ) -> None:
        """Record the outcome; `slot` is the `Decision.slot` of the matching `check`."""
        ...
