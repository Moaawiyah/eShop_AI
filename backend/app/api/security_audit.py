"""Queues selected security events for the audit log (FR-PLAT-011).

The request only appends a small record, after the response and the same way for every kind of
account; it does no lookup, Redis call or write. One writer task, started by the lifespan,
writes what is queued on a jittered interval, one entry at a time, so it holds at most one
pooled connection and its work is not tied to the request that caused it.

The queue is in memory and bounded, in four lanes so that cheap noise does not displace other
entries: events known to come from a back-office session, refused (429) sign-ins, sign-in
failures that match no account, and the rest. An entry is lost (the event stays in the log) when
its lane or the client network's share of it is full, when the process is killed, or when a
shutdown cannot write it within `DRAIN_LIMIT_SECONDS`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections import Counter, deque

from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.security_audit_write import PendingEntry, write_entry
from app.core.context import get_request_id
from app.core.security_events import collect_security_events
from app.database.engine import Database
from app.platform.audit.security_rules import RULES
from app.platform.rate_limit import RateLimiter
from app.platform.rate_limit_http import visitor_network

QUEUE_LIMIT = 1000  # per lane
NETWORK_SHARE = 100  # of a lane, so that one client network cannot fill it
INTERVAL_SECONDS = (0.5, 1.5)  # the writer waits a random time in this range
DRAIN_LIMIT_SECONDS = 3.0

logger = logging.getLogger(__name__)


def lane_of(entry: PendingEntry) -> str:
    """Decided from what the request already knows, never from a lookup."""
    if entry.rule.staff_caller or entry.event.fields.get("is_staff") is True:
        return "staff"
    if entry.event.name == "sign_in_locked":
        return "locked"
    nobody = entry.event.name == "sign_in_failed" and entry.event.account_id is None
    return "unknown" if nobody else "account"


class SecurityAuditQueue:
    def __init__(self, database: Database, limiter: RateLimiter) -> None:
        self._database, self._limiter = database, limiter
        self._pending: deque[PendingEntry] = deque()
        self._per_lane: Counter[str] = Counter()
        self._per_network: Counter[tuple[str, str]] = Counter()
        self._lock = asyncio.Lock()  # one writer at a time: one connection
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def __len__(self) -> int:
        return len(self._pending)

    def append(self, entry: PendingEntry) -> None:
        lane = lane_of(entry)
        share = (lane, entry.network)
        if self._per_lane[lane] >= QUEUE_LIMIT or self._per_network[share] >= NETWORK_SHARE:
            logger.warning("Security audit entry dropped: queue full")
            return
        self._pending.append(entry)
        self._per_lane[lane] += 1
        self._per_network[share] += 1

    async def flush(self) -> None:
        """Write what is queued now; entries added meanwhile wait for the next turn."""
        async with self._lock:
            for _ in range(len(self._pending)):
                entry = self._pending.popleft()
                lane = lane_of(entry)
                self._per_lane[lane] -= 1
                self._per_network[(lane, entry.network)] -= 1
                if not self._per_network[(lane, entry.network)]:
                    del self._per_network[(lane, entry.network)]
                await write_entry(self._database, self._limiter, entry)

    def start(self) -> None:
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="security-audit-writer")

    async def close(self) -> None:
        """Stop the writer and write the rest, for at most `DRAIN_LIMIT_SECONDS`."""
        self._stopping.set()
        try:
            async with asyncio.timeout(DRAIN_LIMIT_SECONDS):
                if self._task is not None:
                    await self._task
                await self.flush()
        except TimeoutError:
            logger.warning("Security audit entries not written at shutdown: %d", len(self))
        self._task = None

    async def _run(self) -> None:
        while not self._stopping.is_set():
            wait = random.uniform(*INTERVAL_SECONDS)  # noqa: S311 (spreads writes, no secret)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), wait)
            await self.flush()


class SecurityAuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with collect_security_events() as events:
            try:
                await self.app(scope, receive, send)
            finally:
                for event in events:
                    if rule := RULES.get(event.name):
                        request = Request(scope)
                        scope["app"].state.security_audit.append(
                            PendingEntry(
                                rule,
                                event,
                                visitor_network(request),
                                request.url.path,
                                get_request_id(),
                            )
                        )
