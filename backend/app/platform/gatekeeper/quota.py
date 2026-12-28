"""Atomic outbound quota, spending and concurrency counters (FR-PLAT-004, ADR-0003).

One Lua script checks every limit first and only then charges all of them, so parallel
checks never exceed a quota and a denied call consumes nothing. Windows are keyed by the
UTC period (`...:m:202612161530`), so rollover needs no cleanup; keys expire on their own.
Concurrency slots are a sorted set scored by expiry time: crashed callers' slots lapse
after the slot TTL. All keys live under `eshop:gk:` (inside the Redis ACL prefix).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from enum import IntEnum

from redis.asyncio import Redis

from app.core.settings_gatekeeper import ProviderPolicy
from app.database.redis import redis_key

SCRIPT = """
local now = tonumber(ARGV[9])
redis.call('ZREMRANGEBYSCORE', KEYS[6], '-inf', now)
if tonumber(ARGV[8]) <= redis.call('ZCARD', KEYS[6]) then return 1 end
local units, cents = tonumber(ARGV[6]), tonumber(ARGV[7])
local function over(key, limit, add)
  local cap = tonumber(limit)
  if cap < 0 then return false end
  return tonumber(redis.call('GET', key) or '0') + add > cap
end
if over(KEYS[1], ARGV[1], units) then return 2 end
if over(KEYS[2], ARGV[2], units) then return 3 end
if over(KEYS[3], ARGV[3], units) then return 4 end
if over(KEYS[4], ARGV[4], cents) then return 5 end
if over(KEYS[5], ARGV[5], cents) then return 6 end
local function charge(key, add, ttl)
  redis.call('INCRBY', key, add)
  if redis.call('TTL', key) < 0 then redis.call('EXPIRE', key, ttl) end
end
charge(KEYS[1], units, 120)
charge(KEYS[2], units, 7200)
charge(KEYS[3], units, 172800)
charge(KEYS[4], cents, 172800)
charge(KEYS[5], cents, 3456000)
redis.call('ZADD', KEYS[6], now + tonumber(ARGV[10]), ARGV[11])
redis.call('PEXPIRE', KEYS[6], tonumber(ARGV[10]) * 2)
return 0
"""

# Frees the caller's own slot (the token `check` returned), never another caller's. Without a
# token (a caller that predates slot tokens) the oldest slot is freed, as before.
RELEASE_SCRIPT = """
if ARGV[1] then redis.call('ZREM', KEYS[1], ARGV[1]) else redis.call('ZPOPMIN', KEYS[1]) end
return 0
"""


class Verdict(IntEnum):
    ALLOWED = 0
    CONCURRENCY = 1
    MINUTE = 2
    HOUR = 3
    DAY = 4
    BUDGET_DAY = 5
    BUDGET_MONTH = 6


REASONS = {
    Verdict.CONCURRENCY: "concurrency_limit_reached",
    Verdict.MINUTE: "quota_minute_exhausted",
    Verdict.HOUR: "quota_hour_exhausted",
    Verdict.DAY: "quota_day_exhausted",
    Verdict.BUDGET_DAY: "budget_day_exhausted",
    Verdict.BUDGET_MONTH: "budget_month_exhausted",
}
CONCURRENCY_RETRY_SECONDS = 1.0
NO_LIMIT = -1


def seconds_until(verdict: Verdict, now: float) -> float:
    """Seconds to the start of the next UTC minute, hour, day or month."""
    moment = datetime.fromtimestamp(now, UTC)
    if verdict is Verdict.MINUTE:
        return max(1.0, 60 - moment.second - moment.microsecond / 1e6)
    if verdict is Verdict.HOUR:
        return max(1.0, 3600 - moment.minute * 60 - moment.second)
    if verdict is Verdict.BUDGET_MONTH:
        year, month = (
            (moment.year + 1, 1) if moment.month == 12 else (moment.year, moment.month + 1)
        )
        return max(1.0, datetime(year, month, 1, tzinfo=UTC).timestamp() - now)
    if verdict in (Verdict.DAY, Verdict.BUDGET_DAY):
        return max(1.0, 86400 - (now % 86400))
    return CONCURRENCY_RETRY_SECONDS


def request_day_key(provider: str, now: float) -> str:
    """The provider's daily request counter."""
    day = datetime.fromtimestamp(now, UTC).strftime("%Y%m%d")
    return redis_key("gk", "out", provider, "req", "d", day)


def spend_day_key(provider: str, now: float) -> str:
    """The provider's daily spending counter (cents), shared with the AI token budget."""
    day = datetime.fromtimestamp(now, UTC).strftime("%Y%m%d")
    return redis_key("gk", "out", provider, "spend", "d", day)


def spend_month_key(provider: str, now: float) -> str:
    """The provider's monthly spending counter (cents), shared with the AI token budget."""
    month = datetime.fromtimestamp(now, UTC).strftime("%Y%m")
    return redis_key("gk", "out", provider, "spend", "M", month)


class OutboundLimiter:
    def __init__(self, client: Redis) -> None:
        self._check = client.register_script(SCRIPT)
        self._release = client.register_script(RELEASE_SCRIPT)

    @staticmethod
    def _keys(provider: str, now: float) -> list[str]:
        moment = datetime.fromtimestamp(now, UTC)
        stamp = {
            "m": moment.strftime("%Y%m%d%H%M"),
            "h": moment.strftime("%Y%m%d%H"),
        }
        return [
            redis_key("gk", "out", provider, "req", "m", stamp["m"]),
            redis_key("gk", "out", provider, "req", "h", stamp["h"]),
            request_day_key(provider, now),
            spend_day_key(provider, now),
            spend_month_key(provider, now),
            redis_key("gk", "out", provider, "slots"),
        ]

    async def acquire(
        self,
        provider: str,
        policy: ProviderPolicy,
        units: int,
        now: float,
        slot_ttl: int,
        token: str,
    ) -> Verdict:
        """Charge one call; Redis errors propagate (the Gatekeeper fails closed)."""

        def cap(limit: int | None) -> int:
            return NO_LIMIT if limit is None else limit

        result = await self._check(
            keys=self._keys(provider, now),
            args=[
                cap(policy.requests_per_minute),
                cap(policy.requests_per_hour),
                cap(policy.requests_per_day),
                cap(policy.budget_cents_per_day),
                cap(policy.budget_cents_per_month),
                units,
                units * policy.cost_per_request_cents,
                policy.max_concurrency,
                math.floor(now * 1000),
                slot_ttl * 1000,
                token,
            ],
        )
        return Verdict(int(result))

    async def release(self, provider: str, now: float, token: str | None = None) -> None:
        await self._release(keys=[self._keys(provider, now)[5]], args=[token] if token else [])
