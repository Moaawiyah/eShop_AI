"""Ends kept-alive connections before the process stops (SHOP-086).

Uvicorn closes every idle connection when it gets SIGTERM. A request that the frontend sends on one
of them in that moment is lost, and a POST must not be repeated. So the chart's `preStop` creates a
file a few seconds earlier: from then on every answer carries `Connection: close`. Uvicorn ends the
connection after it, the frontend drops it from its pool, and none is left when the signal comes.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)
CHECK_SECONDS = 0.25  # at most four looks a second, however many requests there are


class DrainSignal:
    def __init__(self, path: Path, clock: Callable[[], float] = time.monotonic) -> None:
        self._path = path
        self._clock = clock
        self._next_look = clock()
        self._active = False

    def forget_old(self) -> None:
        """`/tmp` outlives a restart of the container within its pod, and so would the file."""
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning("Old drain file not removed (%s)", type(error).__name__)

    def active(self) -> bool:
        now = self._clock()
        if now >= self._next_look:
            self._next_look = now + CHECK_SECONDS
            before, self._active = self._active, self._path.exists()
            if self._active and not before:
                logger.info("Draining: each connection ends after its answer")
        return self._active


class DrainMiddleware:
    """The outermost one, so that error answers of the others are covered too."""

    def __init__(self, app: ASGIApp, signal: DrainSignal) -> None:
        self.app = app
        self._signal = signal

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_and_end(message: Message) -> None:
            if message["type"] == "http.response.start" and self._signal.active():
                MutableHeaders(scope=message)["Connection"] = "close"
            await send(message)

        await self.app(scope, receive, send_and_end)
