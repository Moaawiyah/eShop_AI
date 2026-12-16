"""Handler registry and the context passed to handlers (ADR-0016).

Handlers are registered by the composition root (`app.handlers`); this package never
imports modules. A handler must be idempotent, commit its own work in small transactions,
call `hold_lease` (fencing) first in every transaction whose effects must not come from a stale
execution, and raise `TransientJobError` (retry) or `PermanentJobError` (dead-letter). Any other
exception is treated as transient.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.platform.jobs.errors import JobError


@dataclass(frozen=True, slots=True)
class JobContext:
    job_id: int
    job_type: str
    payload: dict[str, Any]
    attempt: int
    correlation_id: str
    actor_id: int | None = None
    max_attempts: int = 0  # 0: unknown; handlers use it to tell a final attempt from a retry
    worker_id: str = ""  # the lease owner; "" (direct calls in tests) disables lease fencing


@dataclass(frozen=True, slots=True)
class JobResult:
    """Optional handler result: `partial` marks `partially_succeeded`; `summary` holds
    counts only (no personal data)."""

    partial: bool = False
    summary: dict[str, Any] = field(default_factory=dict)


JobHandler = Callable[[JobContext], Awaitable[JobResult | None]]


class JobRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, JobHandler] = {}

    def register(self, job_type: str, handler: JobHandler) -> None:
        if job_type in self._handlers:
            raise JobError(f"handler already registered for {job_type!r}")
        self._handlers[job_type] = handler

    def get(self, job_type: str) -> JobHandler | None:
        return self._handlers.get(job_type)

    def job_types(self) -> list[str]:
        return sorted(self._handlers)
