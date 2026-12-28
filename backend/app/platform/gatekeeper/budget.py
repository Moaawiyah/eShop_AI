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
from app.platform.gatekeeper.quota import NO_LIMIT, spend_day_key, spend_month_key

# Reserves tokens and (for real providers) cents in one script, so parallel reservations
# cannot exceed any budget and a denial consumes nothing. KEYS: day tokens, daily spend and
# monthly spend (the Gatekeeper spending counters), then the optional session tokens and the
# optional per-client-address hourly tokens (ARGV 8: has session key, 9: address cap, 10: its TTL),
# then the optional per-turn tokens (ARGV 11: turn cap, 0 = none; 12: its TTL).
RESERVE_SCRIPT = """
local est, cents = tonumber(ARGV[1]), tonumber(ARGV[5])
local day = tonumber(redis.call('GET', KEYS[1]) or '0')
if day + est > tonumber(ARGV[3]) then return 2 end
if cents > 0 then
  local spent = tonumber(redis.call('GET', KEYS[2]) or '0')
  if spent + cents > tonumber(ARGV[6]) then return 3 end
  local month_cap = tonumber(ARGV[7])
  if month_cap >= 0 then
    local month = tonumber(redis.call('GET', KEYS[3]) or '0')
    if month + cents > month_cap then return 4 end
  end
end
local has_session, ip_cap = tonumber(ARGV[8]), tonumber(ARGV[9])
local turn_cap = tonumber(ARGV[11])
local next_key, session_key, ip_key, turn_key = 4, nil, nil, nil
if has_session == 1 then session_key = KEYS[next_key]; next_key = next_key + 1 end
if ip_cap > 0 then ip_key = KEYS[next_key]; next_key = next_key + 1 end
if turn_cap > 0 then turn_key = KEYS[next_key] end
if session_key then
  local sess = tonumber(redis.call('GET', session_key) or '0')
  if sess + est > tonumber(ARGV[2]) then return 1 end
end
if ip_key then
  local used = tonumber(redis.call('GET', ip_key) or '0')
  if used + est > ip_cap then return 5 end
end
if turn_key then
  local turn = tonumber(redis.call('GET', turn_key) or '0')
  if turn + est > turn_cap then return 6 end
end
if session_key then
  redis.call('INCRBY', session_key, est)
  if redis.call('TTL', session_key) < 0 then
    redis.call('EXPIRE', session_key, tonumber(ARGV[4]))
  end
end
if ip_key then
  redis.call('INCRBY', ip_key, est)
  if redis.call('TTL', ip_key) < 0 then redis.call('EXPIRE', ip_key, tonumber(ARGV[10])) end
end
if turn_key then
  redis.call('INCRBY', turn_key, est)
  if redis.call('TTL', turn_key) < 0 then redis.call('EXPIRE', turn_key, tonumber(ARGV[12])) end
end
redis.call('INCRBY', KEYS[1], est)
if redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], 172800) end
if cents > 0 then
  redis.call('INCRBY', KEYS[2], cents)
  if redis.call('TTL', KEYS[2]) < 0 then redis.call('EXPIRE', KEYS[2], 172800) end
  redis.call('INCRBY', KEYS[3], cents)
  if redis.call('TTL', KEYS[3]) < 0 then redis.call('EXPIRE', KEYS[3], 3456000) end
end
return 0
"""

# Settles with the actual usage (a negative delta frees the reservation). KEYS as above.
SETTLE_SCRIPT = """
local tokens, cents = tonumber(ARGV[1]), tonumber(ARGV[2])
local function add(key, delta)
  local value = tonumber(redis.call('GET', key) or '0') + delta
  if value < 0 then value = 0 end
  redis.call('SET', key, value, 'KEEPTTL')
end
add(KEYS[1], tokens)
if cents ~= 0 then add(KEYS[2], cents) add(KEYS[3], cents) end
for i = 4, #KEYS do add(KEYS[i], tokens) end
return 0
"""

SESSION_TTL_SECONDS = 86_400
IP_WINDOW_SECONDS = 3_600  # the per-address token budget is a fixed one-hour window
REQUEST_OVER, SESSION_OVER, DAY_OVER = (
    "token_budget_request",
    "token_budget_session",
    "token_budget_day",
)
IP_OVER = "token_budget_ip"  # AI_TOKENS_PER_IP_PER_HOUR
TURN_OVER = "token_budget_turn"  # AI_TOKENS_PER_TURN (all calls of one turn together)
TURN_TTL_SECONDS = 900  # a turn lasts at most a few minutes; the counter is garbage after that
SPEND_OVER = "spend_budget_day"
SPEND_MONTH_OVER = "spend_budget_month"
REAL_PROVIDER_OFF = "token_budget_real_provider_off"  # AI_REAL_PROVIDER_TOKENS_PER_DAY=0
REAL_SPEND_OFF = "spend_budget_real_provider_off"  # AI_REAL_PROVIDER_CENTS_PER_DAY=0
PRICE_UNKNOWN = "spend_price_unknown"  # LLM_PRICE_* not set for a real provider
NO_RETRY_REASONS = frozenset(
    {REQUEST_OVER, TURN_OVER, REAL_PROVIDER_OFF, REAL_SPEND_OFF, PRICE_UNKNOWN}
)
# Providers on the normal AI budgets; every other provider name is a real provider and is
# also capped by `real_provider_per_day` (ADR-0020). "llm" is the default scope label.
MOCK_PROVIDERS = frozenset({"mock", "llm"})


def is_mock_provider(provider: str) -> bool:
    return provider.strip().lower() in MOCK_PROVIDERS


@dataclass(frozen=True, slots=True)
class TokenScope:
    """Who is spending tokens: a provider label and an optional session identifier."""

    provider: str = "llm"
    session_id: str | None = None
    # Opaque key of the client address (an IPv6 /64 prefix counts as one address), hashed here.
    client_key: str | None = None
    # Opaque random ID of one assistant turn: every provider call of the turn reserves against
    # the same `per_turn` counter (SHOP-082). None: no per-turn cap.
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class BudgetUse:
    """Since 00:00 UTC, open reservations included."""

    tokens: int
    tokens_limit: int
    cents: int
    cents_limit: int


class TokenBudget:
    def __init__(self, client: Redis, limits: TokenLimits) -> None:
        self._client = client
        self._reserve = client.register_script(RESERVE_SCRIPT)
        self._settle = client.register_script(SETTLE_SCRIPT)
        self.limits = limits

    def _keys(self, scope: TokenScope, now: float) -> list[str]:
        day = datetime.fromtimestamp(now, UTC).strftime("%Y%m%d")
        keys = [
            redis_key("gk", "ai", scope.provider, "day", day),
            spend_day_key(scope.provider, now),
            spend_month_key(scope.provider, now),
        ]
        if scope.session_id is not None:
            digest = hashlib.sha256(scope.session_id.encode()).hexdigest()[:32]
            keys.append(redis_key("gk", "ai", scope.provider, "session", digest))
        if self._uses_address(scope):
            digest = hashlib.sha256(str(scope.client_key).encode()).hexdigest()[:32]
            keys.append(redis_key("gk", "ai", scope.provider, "ip", digest))
        if self._uses_turn(scope):
            digest = hashlib.sha256(str(scope.turn_id).encode()).hexdigest()[:32]
            keys.append(redis_key("gk", "ai", scope.provider, "turn", digest))
        return keys

    def _uses_turn(self, scope: TokenScope) -> bool:
        return self.limits.per_turn > 0 and scope.turn_id is not None

    def _uses_address(self, scope: TokenScope) -> bool:
        return self.limits.per_ip_per_hour > 0 and scope.client_key is not None

    def _day_limits(self, provider: str, policy_cents_cap: int | None) -> tuple[int, int]:
        """`(tokens, cents)` the provider may use a day; the mock spends no money."""
        if is_mock_provider(provider):
            return self.limits.per_day, 0
        cents = self.limits.real_provider_cents_per_day
        if policy_cents_cap is not None:
            cents = min(cents, policy_cents_cap)
        return min(self.limits.per_day, self.limits.real_provider_per_day), cents

    async def use(self, provider: str, now: float, policy_cents_cap: int | None) -> BudgetUse:
        """Read today's counters. Redis errors propagate."""
        day_key, spend_key, _ = self._keys(TokenScope(provider), now)
        tokens, cents = await self._client.mget(day_key, spend_key)
        tokens_limit, cents_limit = self._day_limits(provider, policy_cents_cap)
        return BudgetUse(int(tokens or 0), tokens_limit, int(cents or 0), cents_limit)

    async def reserve(
        self,
        scope: TokenScope,
        estimated: int,
        now: float,
        *,
        cents: int = 0,
        policy_cents_cap: int | None = None,
        policy_month_cents_cap: int | None = None,
    ) -> str | None:
        """None when tokens (and `cents` for a real provider) are reserved, else the denial
        reason. `policy_cents_cap` and `policy_month_cents_cap` are the provider policy's
        `budget_cents_per_day` and `budget_cents_per_month` (the counters `check` charges).
        Redis errors propagate."""
        if estimated < 0 or cents < 0 or estimated > self.limits.per_request:
            return REQUEST_OVER
        month_cap = NO_LIMIT
        per_day, cents_cap = self._day_limits(scope.provider, policy_cents_cap)
        if is_mock_provider(scope.provider):
            cents = 0  # the mock spends no money
        else:
            if self.limits.real_provider_per_day <= 0:
                return REAL_PROVIDER_OFF
            if self.limits.real_provider_cents_per_day <= 0:
                return REAL_SPEND_OFF
            if policy_month_cents_cap is not None:
                month_cap = policy_month_cents_cap
        result = int(
            await self._reserve(
                keys=self._keys(scope, now),
                args=[estimated, self.limits.per_session, per_day, SESSION_TTL_SECONDS, cents,
                      cents_cap, month_cap, int(scope.session_id is not None),
                      self.limits.per_ip_per_hour if self._uses_address(scope) else 0,
                      IP_WINDOW_SECONDS,
                      self.limits.per_turn if self._uses_turn(scope) else 0, TURN_TTL_SECONDS],
            )
        )  # fmt: skip
        return {
            0: None,
            1: SESSION_OVER,
            2: DAY_OVER,
            3: SPEND_OVER,
            4: SPEND_MONTH_OVER,
            5: IP_OVER,
            6: TURN_OVER,
        }[result]

    async def settle(
        self,
        scope: TokenScope,
        actual: int,
        reserved: int,
        now: float,
        *,
        actual_cents: int = 0,
        reserved_cents: int = 0,
    ) -> None:
        cents = (
            0 if is_mock_provider(scope.provider) else max(0, actual_cents) - max(0, reserved_cents)
        )
        await self._settle(
            keys=self._keys(scope, now), args=[max(0, actual) - max(0, reserved), cents]
        )


__all__ = ["PRICE_UNKNOWN", "BudgetUse", "TokenBudget", "TokenScope", "is_mock_provider"]
