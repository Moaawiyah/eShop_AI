"""Bounded keyword fallback while Redis is down (SHOP-082).

With Redis unavailable the assistant limits fail open (no rate limit, no stream slots) and
every message is answered by keyword search on PostgreSQL. Left alone, an outage would turn
all assistant traffic into unbounded concurrent catalog searches. Per process this guard:

* allows at most `AI_DEGRADED_MAX_CONCURRENCY` such searches at once (an `asyncio.Semaphore`,
  never waited on: the excess is refused at once, so nothing queues);
* allows each client address `AI_DEGRADED_PER_IP_PER_MINUTE` searches a minute (429 above it);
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
from app.modules.ai.errors import AssistantBusyError, DegradedRateLimitedError

MAX_CLIENTS = 10_000


class DegradedGuard:
    def __init__(
        self,
        max_concurrency: int,
        rate_per_second: float,
        burst: int,
        clock: Callable[[], float] = time.monotonic,
        per_client_per_minute: int = 12,
    ) -> None:
        self._per_client = per_client_per_minute
        self._clients: dict[str, list[float]] = {}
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

    def _client_allowed(self, client_key: str) -> bool:
        """In-process fixed-minute allowance per client address (SHOP-082, OWASP L-4): the shared
        limiters are down, so each process counts for itself. At most `MAX_CLIENTS` addresses are
        tracked; the oldest entries go first, so memory stays bounded."""
        now = self._clock()
        hits = [t for t in self._clients.pop(client_key, []) if now - t < 60]
        allowed = len(hits) < self._per_client
        if allowed:
            hits.append(now)
        self._clients[client_key] = hits  # re-inserted last: dicts keep insertion order
        while len(self._clients) > MAX_CLIENTS:
            del self._clients[next(iter(self._clients))]
        return allowed

    @asynccontextmanager
    async def search(self, client_key: str = "") -> AsyncIterator[None]:
        """Hold one degraded search slot for the block, or raise `AssistantBusyError` at once.
        There is no `await` between the checks and the acquisition, so they are atomic on the
        event loop."""
        if not self._client_allowed(client_key):
            security_event("ai_degraded_rejected", reason="client")
            raise DegradedRateLimitedError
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
