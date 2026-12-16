"""Facade over the existing inbound rate limiter (SHOP-033, ADR-0012, ADR-0014).

Inbound behaviour is unchanged (the HTTP dependencies keep using the same limiter and
rules; sign-in fails closed, search fails open). The facade gives the Gatekeeper one place
that lists every configured limit and counts hits through the same Redis counters.
"""

from __future__ import annotations

from dataclasses import fields

from app.platform.rate_limit import RateDecision, RateLimiter, RateRule, RateRules


class InboundLimits:
    def __init__(self, limiter: RateLimiter, rules: RateRules) -> None:
        self._limiter = limiter
        self._rules = rules

    def rule(self, name: str) -> RateRule:
        """The configured rule by field name (e.g. `signin_ip`); unknown names raise KeyError."""
        names = {field.name for field in fields(self._rules)}
        if name not in names:
            raise KeyError(name)
        rule: RateRule = getattr(self._rules, name)
        return rule

    def describe(self) -> dict[str, dict[str, int]]:
        """Read-only view of all inbound limits (no counters, no identifiers)."""
        return {
            field.name: {
                "limit": getattr(self._rules, field.name).limit,
                "window_seconds": getattr(self._rules, field.name).window_seconds,
                "backoff_max_seconds": getattr(self._rules, field.name).backoff_max_seconds,
            }
            for field in fields(self._rules)
        }

    async def hit(self, name: str, identifier: str) -> RateDecision:
        """Count one attempt; Redis errors propagate so the caller applies its fail mode."""
        return await self._limiter.hit(self.rule(name), identifier)
