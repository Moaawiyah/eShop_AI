"""Default outbound policies (external calls are disabled by default, ADR-0017).

`OutboundPolicy` itself is defined in `app.platform.outbound_policy` (re-exported
here) so SHOP-054's Gatekeeper can implement it from the platform layer.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from app.platform.outbound_policy import Decision, OutboundPolicy

__all__ = ["Decision", "DenyAllPolicy", "EnabledProvidersPolicy", "OutboundPolicy"]

logger = logging.getLogger(__name__)


class DenyAllPolicy:
    """Refuses every external call."""

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision:
        return Decision.deny("external_calls_disabled")

    async def record(
        self,
        provider: str,
        operation: str,
        cost: int,
        *,
        success: bool,
        slot: str | None = None,
    ) -> None:
        return None


class EnabledProvidersPolicy:
    """Allows a provider only when it is explicitly enabled and external sources are on.

    Quotas are not enforced here; the Gatekeeper (SHOP-054) wraps or replaces this.
    """

    def __init__(self, enabled_providers: Iterable[str], *, external_sources_enabled: bool) -> None:
        self._enabled = frozenset(name.strip().lower() for name in enabled_providers)
        self._external = external_sources_enabled

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision:
        if not self._external:
            return Decision.deny("external_sources_disabled")
        if provider.lower() not in self._enabled:
            return Decision.deny("provider_disabled")
        return Decision.allow()

    async def record(
        self,
        provider: str,
        operation: str,
        cost: int,
        *,
        success: bool,
        slot: str | None = None,
    ) -> None:
        logger.debug("outbound call recorded", extra={"provider": provider, "success": success})
