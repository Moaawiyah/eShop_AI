"""In-process call rate limiter for the external MCP server (SHOP-073).

A token bucket refilled at the per-minute rate, with a burst cap of `MAX_BURST` calls. It is
per process on purpose: the stdio server has exactly one client and no Redis dependency.
Every attempt counts, allowed or not, so probing for tools costs budget too.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from app.integrations.mcp.errors import ToolRateLimitedError

MAX_BURST = 10  # a short burst never exceeds this, whatever the per-minute rate


class CallRateLimiter:
    def __init__(self, calls_per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        if calls_per_minute < 1:
            raise ValueError("The call rate must be at least 1 per minute.")
        self._capacity = float(min(calls_per_minute, MAX_BURST))
        self._rate = calls_per_minute / 60.0  # tokens per second
        self._clock = clock
        self._tokens = self._capacity
        self._updated = clock()

    def consume(self) -> None:
        now = self._clock()
        self._tokens = min(self._capacity, self._tokens + (now - self._updated) * self._rate)
        self._updated = now
        if self._tokens < 1.0:
            raise ToolRateLimitedError
        self._tokens -= 1.0
