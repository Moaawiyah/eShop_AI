"""Readiness state and dependency checks (ARCHITECTURE sections 3.6 and 8).

The application is ready when start-up has finished and every *critical*
dependency check passes. Non-critical checks still run (their failures are
logged by the check) but keep the instance in rotation: the service degrades
instead of disappearing (ARCHITECTURE 12.5). PostgreSQL is critical
(SHOP-023); Redis is not (SHOP-030); Watchdog checks arrive in M8.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

ReadinessCheck = Callable[[], Awaitable[bool]]


class Readiness:
    """Starts not ready; checks never raise (they return False on failure)."""

    def __init__(self) -> None:
        self._ready = False
        self._checks: dict[str, tuple[ReadinessCheck, bool]] = {}

    @property
    def is_ready(self) -> bool:
        """Lifecycle state only: start-up finished and shutdown not begun."""
        return self._ready

    def mark_ready(self) -> None:
        self._ready = True

    def mark_not_ready(self) -> None:
        self._ready = False

    def register_check(self, name: str, check: ReadinessCheck, *, critical: bool = True) -> None:
        self._checks[name] = (check, critical)

    @property
    def check_names(self) -> list[str]:
        return sorted(self._checks)

    @property
    def critical_check_names(self) -> list[str]:
        return sorted(name for name, (_, critical) in self._checks.items() if critical)

    async def evaluate(self) -> bool:
        """Lifecycle ready and every critical check passes (all checks run in order)."""
        if not self._ready:
            return False
        ready = True
        for check, critical in self._checks.values():
            if not await check() and critical:
                ready = False
        return ready
