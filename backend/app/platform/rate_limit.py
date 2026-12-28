"""Shared inbound rate limits in Redis (SHOP-033, SECURITY section 9, ADR-0012).

Fixed-window counters under `eshop:rl:<scope>:<sha256(identifier)>:...`, so every
application instance enforces the same limits. One atomic Lua script per hit
(no race between INCR and EXPIRE, one round trip). Chosen over the `limits`
library (MIT) although that supports a custom `key_prefix` (so `eshop:rl` would
satisfy the ACL `~eshop:*`): it opens its own Redis connection from a URI that
would embed our credentials, and its windows offer no progressive lockout, which
the sign-in rule needs. The script is about twenty lines and shares `RedisStore`.

Progressive back-off (rules with `backoff_max_seconds`): the hit that exceeds
the limit starts a lockout of one window; every repeated violation doubles it
(window, 2x, 4x, ...) up to the cap. While locked, attempts are refused without
being counted. The strike counter decays after twice the cap. Rules without
back-off simply refuse until their window ends and never escalate; the refused hit
is taken back inside the same script, so their counter never passes the limit.

`hit_all` checks several plain windows and charges all of them or none, in one script.

`refund` gives back one hit, so that rules can count FAILED attempts only: the
caller charges every attempt up front (atomic, no check-then-act race) and refunds
it when the attempt succeeds.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, fields

from app.core.settings_limits import LimitSettings
from app.database.redis import RedisStore, redis_key

SCRIPT = """
local lock_ttl = redis.call('PTTL', KEYS[2])
if lock_ttl > 0 then return {0, lock_ttl} end
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[2]) * 1000) end
if count <= tonumber(ARGV[1]) then return {1, 0} end
local cap = tonumber(ARGV[3])
if cap > 0 then
  local strikes = redis.call('INCR', KEYS[3])
  redis.call('EXPIRE', KEYS[3], cap * 2)
  local lock = math.min(math.floor(tonumber(ARGV[2]) * 2 ^ (strikes - 1)), cap)
  redis.call('SET', KEYS[2], '1', 'EX', lock)
  redis.call('DEL', KEYS[1])
  return {0, lock * 1000}
end
local wait = math.max(redis.call('PTTL', KEYS[1]), 1000)
if cap == 0 then redis.call('DECR', KEYS[1]) end
return {0, wait}
"""

# KEYS: one counter per plain window; ARGV: limit and window seconds of each. Returns one wait
# in milliseconds per window (0: it has room); nothing is charged unless all have room.
TOGETHER_SCRIPT = """
local waits, full = {}, false
for i, key in ipairs(KEYS) do
  waits[i] = 0
  if tonumber(redis.call('GET', key) or '0') >= tonumber(ARGV[2 * i - 1]) then
    waits[i] = math.max(redis.call('PTTL', key), 1000)
    full = true
  end
end
if not full then
  for i, key in ipairs(KEYS) do
    if redis.call('INCR', key) == 1 then
      redis.call('PEXPIRE', key, tonumber(ARGV[2 * i]) * 1000)
    end
  end
end
return waits
"""


@dataclass(frozen=True, slots=True)
class RateRule:
    scope: str
    limit: int
    window_seconds: int
    backoff_max_seconds: int = 0  # 0: no progressive lockout


@dataclass(frozen=True, slots=True)
class RateDecision:
    allowed: bool
    retry_after_seconds: int = 0


REFUND_SCRIPT = """
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
if count > 0 then return redis.call('DECR', KEYS[1]) end
return 0
"""


@dataclass(frozen=True, slots=True)
class RateRules:
    """Sign-in: per-account limits are plain windows of failed attempts (a minute and an
    hour; an attacker cannot escalate them to lock the real user out for longer);
    progressive back-off applies to the client network and the (network, account) pair.
    Password changes have their own escalating rule per user: only the session holder
    can trigger it, so it cannot lock out anybody else."""

    signin_ip: RateRule
    signin_pair: RateRule
    signin_account: RateRule
    signin_account_hourly: RateRule
    password_change: RateRule
    registration: RateRule
    search: RateRule
    media: RateRule
    session_write: RateRule
    guest_session: RateRule
    guest_cart_write: RateRule
    mfa_user: RateRule
    mfa_ip: RateRule
    password_reset_account: RateRule
    password_reset_ip: RateRule
    password_reset_confirm: RateRule
    assistant: RateRule  # per assistant session (SHOP-065, SHOP-067)
    assistant_ip: RateRule  # per client network: rotating guest sessions does not reset it
    assistant_global: RateRule  # all clients together, per minute (cost ceiling)

    def scopes(self) -> frozenset[str]:
        """The names of all rules (metric label values)."""
        return frozenset(getattr(self, field.name).scope for field in fields(self))

    @classmethod
    def from_settings(cls, settings: LimitSettings) -> RateRules:
        per_minute = settings.rate_limit_signin_per_minute
        cap = settings.rate_limit_backoff_max_seconds
        return cls(
            signin_ip=RateRule("signin-ip", per_minute, 60, cap),
            signin_pair=RateRule("signin-pair", per_minute, 60, cap),
            signin_account=RateRule("signin-account", per_minute, 60),
            signin_account_hourly=RateRule(
                "signin-account-hour", settings.rate_limit_signin_account_per_hour, 3600
            ),
            password_change=RateRule("password-change", per_minute, 60, cap),
            registration=RateRule("registration", settings.rate_limit_registration_per_hour, 3600),
            search=RateRule("search", settings.rate_limit_search_per_minute, 60),
            media=RateRule("media", settings.rate_limit_media_per_minute, 60),
            mfa_user=RateRule("mfa-user", per_minute, 60, cap),
            mfa_ip=RateRule("mfa-ip", per_minute, 60, cap),
            password_reset_account=RateRule(
                "pwreset-account", settings.rate_limit_password_reset_account_per_hour, 3600
            ),
            password_reset_ip=RateRule(
                "pwreset-ip", settings.rate_limit_password_reset_ip_per_hour, 3600
            ),
            password_reset_confirm=RateRule("pwreset-confirm", per_minute, 60, cap),
            assistant=RateRule(
                "assistant", settings.rate_limit_assistant_per_session_per_hour, 3600
            ),
            assistant_ip=RateRule(
                "assistant-ip", settings.rate_limit_assistant_per_ip_per_hour, 3600
            ),
            assistant_global=RateRule(
                "assistant-global", settings.rate_limit_assistant_global_per_minute, 60
            ),
            guest_session=RateRule(
                "guest-session", settings.rate_limit_guest_session_per_minute, 60
            ),
            guest_cart_write=RateRule(
                "guest-cart", settings.rate_limit_guest_cart_write_per_minute, 60
            ),
            session_write=RateRule(
                "session-write", settings.rate_limit_session_write_per_minute, 60
            ),
        )


class RateLimiter:
    def __init__(self, redis: RedisStore) -> None:
        self._script = redis.client.register_script(SCRIPT)
        self._refund = redis.client.register_script(REFUND_SCRIPT)
        self._together = redis.client.register_script(TOGETHER_SCRIPT)

    @staticmethod
    def _keys(rule: RateRule, identifier: str) -> list[str]:
        digest = hashlib.sha256(identifier.encode()).hexdigest()[:32]  # no raw emails or IPs
        return [redis_key("rl", rule.scope, digest, part) for part in ("count", "lock", "strikes")]

    async def hit(self, rule: RateRule, identifier: str) -> RateDecision:
        """Count one attempt. Redis errors propagate: the caller decides open or closed."""
        allowed, wait_ms = await self._script(
            keys=self._keys(rule, identifier),
            args=[rule.limit, rule.window_seconds, rule.backoff_max_seconds],
        )
        if allowed:
            return RateDecision(True)
        return RateDecision(False, max(1, math.ceil(int(wait_ms) / 1000)))

    async def hit_all(self, checks: list[tuple[RateRule, str]]) -> list[RateDecision]:
        """Count one attempt on every window, or on none when any of them is full.

        A single rule is an ordinary `hit`; several must be plain windows (no back-off).
        """
        if len(checks) < 2:
            return [await self.hit(rule, identifier) for rule, identifier in checks]
        if any(rule.backoff_max_seconds for rule, _ in checks):
            raise ValueError("Only plain windows can be charged together")
        waits = await self._together(
            keys=[self._keys(rule, identifier)[0] for rule, identifier in checks],
            args=[value for rule, _ in checks for value in (rule.limit, rule.window_seconds)],
        )
        return [RateDecision(not int(wait), math.ceil(int(wait) / 1000)) for wait in waits]

    async def refund(self, rule: RateRule, identifier: str) -> None:
        """Give back one counted hit (never below zero); a lockout already set stays."""
        await self._refund(keys=self._keys(rule, identifier)[:1])
