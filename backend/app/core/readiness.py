"""Readiness state and dependency checks (ARCHITECTURE sections 3.6 and 8).

The application is ready when start-up has finished and every *critical*
dependency check passes. Non-critical checks still run (their failures are
logged by the check) but keep the instance in rotation: the service degrades
instead of disappearing (ARCHITECTURE 12.5). PostgreSQL is critical
(SHOP-023); Redis is not (SHOP-030); Watchdog checks arrive in M8.

An orchestrator probe gives up after a second or two, so the answer never waits
for a dependency: all checks run side by side and share one limit. A check that
exceeds it counts as failed but is left to finish, because abandoning a silent
PostgreSQL connection takes the driver a moment. Until then later probes join
it, so there is never more than one check (and one connection) per dependency.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

ReadinessCheck = Callable[[], Awaitable[bool]]
CHECK_LIMIT_SECONDS = 0.8


@dataclass
class _Check:
    name: str
    run: ReadinessCheck
    critical: bool
    task: asyncio.Task[bool] | None = None

    def start(self) -> asyncio.Task[bool]:
        """The running check, or a new one."""
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._guarded())
        return self.task

    async def _guarded(self) -> bool:
        try:
            return await self.run()
        except Exception as error:  # checks should not raise; the type is enough for the log
            logger.warning("Readiness check %s raised %s", self.name, type(error).__name__)
            return False


class Readiness:
    """Starts not ready; a check returns False on failure."""

    def __init__(self, limit_seconds: float = CHECK_LIMIT_SECONDS) -> None:
        self._ready = False
        self._limit = limit_seconds
        self._checks: dict[str, _Check] = {}

    @property
    def is_ready(self) -> bool:
        """Lifecycle state only: start-up finished and shutdown not begun."""
        return self._ready

    def mark_ready(self) -> None:
        self._ready = True

    def mark_not_ready(self) -> None:
        self._ready = False

    def register_check(self, name: str, check: ReadinessCheck, *, critical: bool = True) -> None:
        self._checks[name] = _Check(name, check, critical)

    @property
    def check_names(self) -> list[str]:
        return sorted(self._checks)

    @property
    def critical_check_names(self) -> list[str]:
        return sorted(name for name, check in self._checks.items() if check.critical)

    async def evaluate(self) -> bool:
        """Lifecycle ready and every critical check passes within the limit."""
        if not self._ready:
            return False
        results = await self.results()
        return all(results[name] for name in self.critical_check_names)

    async def results(self) -> dict[str, bool]:
        """Every check's result within the limit (also read by the metrics, SHOP-088)."""
        if not self._checks:
            return {}
        running = {check.start(): name for name, check in self._checks.items()}
        done, _ = await asyncio.wait(running, timeout=self._limit)
        return {
            name: task in done and not task.cancelled() and task.result()
            for task, name in running.items()
        }
