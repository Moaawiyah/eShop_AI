"""Bounded keyword fallback while Redis is down (SHOP-082).

With Redis unavailable the assistant limits fail open (no rate limit, no stream slots) and
every message is answered by keyword search on PostgreSQL. Left alone, an outage would turn
all assistant traffic into unbounded concurrent catalog searches. Per process this guard:

* allows at most `AI_DEGRADED_MAX_CONCURRENCY` such searches at once (an `asyncio.Semaphore`,
  never waited on: the excess is refused at once, so nothing queues);
* spends one token of a bucket per search (`AI_DEGRADED_RATE_PER_SECOND`, burst
  `AI_DEGRADED_BURST`), so sustained throughput is bounded as well.

A refusal is a fast `503 assistant_busy` with `Retry-After`. The bounds are per process by
design: no shared state exists to coordinate them while Redis is down. Total database load is
at most `workers x AI_DEGRADED_MAX_CONCURRENCY` searches.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from app.core.security_events import security_event
from app.modules.ai.errors import AssistantBusyError


class DegradedGuard:
    def __init__(
        self,
        max_concurrency: int,
        rate_per_second: float,
        burst: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._slots = asyncio.Semaphore(max_concurrency)
        self._rate, self._burst, self._clock = rate_per_second, float(burst), clock
        self._tokens, self._refilled = float(burst), clock()

    def _take_token(self) -> bool:
        now = self._clock()
        self._tokens = min(self._burst, self._tokens + (now - self._refilled) * self._rate)
        self._refilled = now
        if self._tokens < 1:
            return False
        self._tokens -= 1
        return True

    @asynccontextmanager
    async def search(self) -> AsyncIterator[None]:
        """Hold one degraded search slot for the block, or raise `AssistantBusyError` at once.
        There is no `await` between the checks and the acquisition, so they are atomic on the
        event loop."""
        if self._slots.locked():
            security_event("ai_degraded_rejected", reason="concurrency")
            raise AssistantBusyError
        if not self._take_token():
            security_event("ai_degraded_rejected", reason="rate")
            raise AssistantBusyError
        await self._slots.acquire()  # not locked: returns without suspending
        try:
            yield
        finally:
            self._slots.release()
