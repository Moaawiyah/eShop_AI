"""The Gatekeeper: enforces outbound provider limits and AI token budgets (FR-PLAT-004).

It implements `OutboundPolicy`, so the shared HTTP client asks it before every request and
no provider call is made without an allow decision. Denials carry a reason, a retry time
and the policy's fallback hint. Outbound and AI checks FAIL CLOSED when Redis is down.
Inbound limits stay in `InboundLimits` (ADR-0014 rules).
"""

from __future__ import annotations

import logging
import time
import uuid

from redis.exceptions import RedisError

from app.core.security_events import security_event
from app.core.settings_gatekeeper import FallbackKind, ProviderKind
from app.core.telemetry import metrics
from app.core.telemetry.catalog import GATEKEEPER_CHECKS
from app.database.redis import RedisStore
from app.platform.gatekeeper.budget import (
    NO_RETRY_REASONS,
    PRICE_UNKNOWN,
    SPEND_MONTH_OVER,
    BudgetUse,
    TokenBudget,
    TokenScope,
    is_mock_provider,
)
from app.platform.gatekeeper.policy import Clock, GatekeeperConfig
from app.platform.gatekeeper.quota import (
    REASONS,
    OutboundLimiter,
    Verdict,
    seconds_until,
)
from app.platform.gatekeeper.reservation import TokenReservation
from app.platform.outbound_policy import Decision

logger = logging.getLogger(__name__)
UNAVAILABLE_RETRY_SECONDS = 30.0
TOKENS = "tokens"  # the operation name of the token budget checks


class Gatekeeper:
    def __init__(
        self, redis: RedisStore, config: GatekeeperConfig, *, clock: Clock = time.time
    ) -> None:
        self._config = config
        self._clock = clock
        self._limiter = OutboundLimiter(redis.client)
        self._tokens = TokenBudget(redis.client, config.tokens)

    def _deny(
        self, provider: str, operation: str, reason: str, retry: float | None, fallback: str
    ) -> Decision:
        security_event(
            "gatekeeper_denied", provider=provider, operation=operation, reason=reason
        )  # no request data, no secrets
        check = TOKENS if operation == TOKENS else "request"
        metrics.count(GATEKEEPER_CHECKS, provider=provider, check=check, result=reason)
        return Decision.deny(reason, retry_after_seconds=retry, fallback=fallback)

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision:
        name, op = provider.strip().lower(), operation.strip().lower()
        policy = self._config.registry.get(name)
        fallback = (policy.fallback if policy else FallbackKind.SKIP).value
        if policy is not None and policy.kind is ProviderKind.LLM:
            # LLM providers have their own switch; the product-source flag never enables them.
            if policy.external and not self._config.external_llm_enabled:
                return self._deny(name, op, "external_llm_disabled", None, fallback)
        elif not self._config.external_sources_enabled and (policy is None or policy.external):
            return self._deny(name, op, "external_sources_disabled", None, fallback)
        if policy is None:
            return self._deny(name, op, "provider_unknown", None, fallback)
        if not policy.enabled:
            return self._deny(name, op, "provider_disabled", None, fallback)
        if policy.allowed_operations and op not in policy.allowed_operations:
            return self._deny(name, op, "operation_not_allowed", None, fallback)
        if cost < 1:
            return self._deny(name, op, "invalid_cost", None, fallback)
        now = self._clock()
        slot = uuid.uuid4().hex
        try:
            verdict = await self._limiter.acquire(
                name, policy, cost, now, self._config.slot_ttl_seconds, slot
            )
        except (RedisError, OSError, TimeoutError):  # fail closed
            logger.warning("Gatekeeper unavailable: outbound call denied")
            return self._deny(
                name, op, "gatekeeper_unavailable", UNAVAILABLE_RETRY_SECONDS, fallback
            )
        if verdict is Verdict.ALLOWED:
            metrics.count(GATEKEEPER_CHECKS, provider=name, check="request", result="allowed")
            return Decision.allow(slot)
        return self._deny(name, op, REASONS[verdict], seconds_until(verdict, now), fallback)

    async def record(
        self,
        provider: str,
        operation: str,
        cost: int,
        *,
        success: bool,
        slot: str | None = None,
    ) -> None:
        """Free the concurrency slot taken by the allowed `check` (always, also after errors)."""
        name = provider.strip().lower()
        if self._config.registry.get(name) is None:
            return
        try:
            await self._limiter.release(name, self._clock(), slot)
        except (RedisError, OSError, TimeoutError):
            logger.warning("Gatekeeper could not release a slot; it expires on its own")
        logger.info(
            "outbound call finished",
            extra={"provider": name, "operation": operation, "success": success},
        )

    def cost_cents(self, input_tokens: int, output_tokens: int) -> int:
        """Token-priced cost in whole cents, rounded up (prices from `LLM_PRICE_*`)."""
        return self._config.prices.cost_cents(input_tokens, output_tokens)

    def reserved_cents(self, scope: TokenScope, estimated: int, cents: int = 0) -> int | None:
        """Cents the Gatekeeper reserves with `estimated` tokens: for a real provider at least
        the priced ceiling of the estimate (a caller cannot skip the cap by passing 0);
        `None` when its prices are unknown. The mock spends no money (0)."""
        if is_mock_provider(scope.provider):
            return 0
        prices = self._config.prices
        if not prices.known:
            return None
        return max(max(0, cents), prices.ceiling_cents(estimated))

    async def check_tokens(self, scope: TokenScope, estimated: int, *, cents: int = 0) -> Decision:
        """Reserve `estimated` tokens and, for a real provider, at least their priced cost in
        cents, atomically against the request, session and daily budgets and the daily
        spending cap. Pair with `record_tokens(..., reserved_cents=reserved_cents(...))`, or
        use `reserve_tokens`, which does it for you."""
        return (await self._reserve(scope, estimated, cents))[0]

    async def _reserve(self, scope: TokenScope, estimated: int, cents: int) -> tuple[Decision, int]:
        fallback = self._config.tokens.fallback.value
        effective = self.reserved_cents(scope, estimated, cents)
        if effective is None:  # real provider without prices: fail closed
            return self._deny(scope.provider, TOKENS, PRICE_UNKNOWN, None, fallback), 0
        policy = self._config.registry.get(scope.provider)
        try:
            reason = await self._tokens.reserve(
                scope,
                estimated,
                self._clock(),
                cents=effective,
                policy_cents_cap=policy.budget_cents_per_day if policy else None,
                policy_month_cents_cap=policy.budget_cents_per_month if policy else None,
            )
        except (RedisError, OSError, TimeoutError):  # fail closed
            logger.warning("Gatekeeper unavailable: AI call denied")
            denied = self._deny(
                scope.provider,
                TOKENS,
                "gatekeeper_unavailable",
                UNAVAILABLE_RETRY_SECONDS,
                fallback,
            )
            return denied, 0
        if reason is None:
            metrics.count(
                GATEKEEPER_CHECKS, provider=scope.provider, check=TOKENS, result="allowed"
            )
            return Decision.allow(), effective
        verdict = Verdict.BUDGET_MONTH if reason == SPEND_MONTH_OVER else Verdict.DAY
        retry = None if reason in NO_RETRY_REASONS else seconds_until(verdict, self._clock())
        return self._deny(scope.provider, TOKENS, reason, retry, fallback), 0

    async def budget_use(self, provider: str) -> BudgetUse:
        """Today's use of the provider's budgets and the budgets themselves (FR-PLAT-005)."""
        policy = self._config.registry.get(provider)
        return await self._tokens.use(
            provider, self._clock(), policy.budget_cents_per_day if policy else None
        )

    async def record_tokens(
        self,
        scope: TokenScope,
        actual: int,
        *,
        reserved: int = 0,
        actual_cents: int = 0,
        reserved_cents: int = 0,
    ) -> None:
        """Settle a reservation with the actual usage (`actual=0` releases it)."""
        await self.settle_at(scope, actual, reserved, actual_cents, reserved_cents, self._clock())

    async def settle_at(
        self,
        scope: TokenScope,
        actual: int,
        reserved: int,
        actual_cents: int,
        reserved_cents: int,
        now: float,
    ) -> None:
        """Settle against the period of the reservation (`now` = time it was made)."""
        try:
            await self._tokens.settle(
                scope,
                actual,
                reserved,
                now,
                actual_cents=actual_cents,
                reserved_cents=reserved_cents,
            )
        except (RedisError, OSError, TimeoutError):
            logger.warning("Gatekeeper could not record token usage")

    async def reserve_tokens(
        self, scope: TokenScope, estimated: int, *, cents: int = 0
    ) -> TokenReservation:
        """Reserve and return a guard: use `async with`, call `settle(...)` after the call;
        leaving the block any other way (error, cancellation) releases both reservations."""
        now = self._clock()
        decision, effective = await self._reserve(scope, estimated, cents)
        return TokenReservation(self, scope, decision, estimated, effective, now)
