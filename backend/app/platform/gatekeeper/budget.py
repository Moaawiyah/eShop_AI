"""AI token budgets: per request, per session and per UTC day (NFR-AI-013..015, SHOP-054).

Interface for the M6 assistant. `check` RESERVES the estimate
atomically (so parallel requests cannot overshoot a budget); `record` settles the
reservation with the actual usage. Session identifiers are hashed in Redis keys.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from redis.asyncio import Redis

from app.database.redis import redis_key
from app.platform.gatekeeper.policy import TokenLimits

RESERVE_SCRIPT = """
local est = tonumber(ARGV[1])
local day = tonumber(redis.call('GET', KEYS[1]) or '0')
if day + est > tonumber(ARGV[3]) then return 2 end
if #KEYS > 1 then
  local sess = tonumber(redis.call('GET', KEYS[2]) or '0')
  if sess + est > tonumber(ARGV[2]) then return 1 end
  redis.call('INCRBY', KEYS[2], est)
  if redis.call('TTL', KEYS[2]) < 0 then redis.call('EXPIRE', KEYS[2], tonumber(ARGV[4])) end
end
redis.call('INCRBY', KEYS[1], est)
if redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], 172800) end
return 0
"""

SETTLE_SCRIPT = """
local delta = tonumber(ARGV[1])
for i = 1, #KEYS do
  local value = tonumber(redis.call('GET', KEYS[i]) or '0') + delta
  if value < 0 then value = 0 end
  redis.call('SET', KEYS[i], value, 'KEEPTTL')
end
return 0
"""

SESSION_TTL_SECONDS = 86_400
REQUEST_OVER, SESSION_OVER, DAY_OVER = (
    "token_budget_request",
    "token_budget_session",
    "token_budget_day",
)
REAL_PROVIDER_OFF = "token_budget_real_provider_off"  # AI_REAL_PROVIDER_TOKENS_PER_DAY=0
NO_RETRY_REASONS = frozenset({REQUEST_OVER, REAL_PROVIDER_OFF})
# Providers on the normal AI budgets; every other provider name is a real provider and is
# also capped by `real_provider_per_day` (ADR-0020). "llm" is the default scope label.
MOCK_PROVIDERS = frozenset({"mock", "llm"})


@dataclass(frozen=True, slots=True)
class TokenScope:
    """Who is spending tokens: a provider label and an optional session identifier."""

    provider: str = "llm"
    session_id: str | None = None


class TokenBudget:
    def __init__(self, client: Redis, limits: TokenLimits) -> None:
        self._reserve = client.register_script(RESERVE_SCRIPT)
        self._settle = client.register_script(SETTLE_SCRIPT)
        self.limits = limits

    @staticmethod
    def _keys(scope: TokenScope, now: float) -> list[str]:
        day = datetime.fromtimestamp(now, UTC).strftime("%Y%m%d")
        keys = [redis_key("gk", "ai", scope.provider, "day", day)]
        if scope.session_id is not None:
            digest = hashlib.sha256(scope.session_id.encode()).hexdigest()[:32]
            keys.append(redis_key("gk", "ai", scope.provider, "session", digest))
        return keys

    async def reserve(self, scope: TokenScope, estimated: int, now: float) -> str | None:
        """None when reserved, else the denial reason. Redis errors propagate."""
        if estimated < 0 or estimated > self.limits.per_request:
            return REQUEST_OVER
        per_day = self.limits.per_day
        if scope.provider.strip().lower() not in MOCK_PROVIDERS:
            if self.limits.real_provider_per_day <= 0:
                return REAL_PROVIDER_OFF
            per_day = min(per_day, self.limits.real_provider_per_day)
        result = int(
            await self._reserve(
                keys=self._keys(scope, now),
                args=[estimated, self.limits.per_session, per_day, SESSION_TTL_SECONDS],
            )
        )
        return {0: None, 1: SESSION_OVER, 2: DAY_OVER}[result]

    async def settle(self, scope: TokenScope, actual: int, reserved: int, now: float) -> None:
        await self._settle(keys=self._keys(scope, now), args=[max(0, actual) - max(0, reserved)])


__all__ = ["TokenBudget", "TokenScope"]
