"""Readiness state and dependency checks (ARCHITECTURE sections 3.6 and 8).

The application is ready when start-up has finished and every registered
dependency check passes. The database check is registered by the
composition root (SHOP-023); Redis arrives in M3 and Watchdog checks in M8.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

ReadinessCheck = Callable[[], Awaitable[bool]]


class Readiness:
    """Starts not ready; checks never raise (they return False on failure)."""

    def __init__(self) -> None:
        self._ready = False
        self._checks: dict[str, ReadinessCheck] = {}

    @property
    def is_ready(self) -> bool:
        """Lifecycle state only: start-up finished and shutdown not begun."""
        return self._ready

    def mark_ready(self) -> None:
        self._ready = True

    def mark_not_ready(self) -> None:
        self._ready = False

    def register_check(self, name: str, check: ReadinessCheck) -> None:
        self._checks[name] = check

    @property
    def check_names(self) -> list[str]:
        return sorted(self._checks)

    async def evaluate(self) -> bool:
        """Lifecycle ready and every dependency check passes (checked in order)."""
        if not self._ready:
            return False
        for check in self._checks.values():
            if not await check():
                return False
        return True
