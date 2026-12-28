"""Registry audit log: one record per call attempt, without arguments or results (NFR-AI-004,
AC-043: a test or the evaluation runner asserts no denied or foreign call occurred)."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from enum import StrEnum

from app.core.telemetry import metrics
from app.core.telemetry.catalog import TOOL_CALLS
from app.integrations.mcp.caller import CallerKind

logger = logging.getLogger(__name__)


class Outcome(StrEnum):
    OK = "ok"
    DENIED_UNKNOWN = "denied_unknown_tool"
    DENIED_NOT_ALLOWED = "denied_not_allow_listed"
    DENIED_SCOPE = "denied_insufficient_scope"
    LIMIT = "call_limit"
    RATE_LIMITED = "rate_limited"
    INVALID_INPUT = "invalid_input"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INVALID_OUTPUT = "invalid_output"


@dataclass(frozen=True, slots=True)
class AuditRecord:
    assistant: str
    tool: str  # a registered name, or "unknown" for any other
    caller_kind: CallerKind | None
    outcome: Outcome
    latency_ms: float | None = None

    @property
    def denied(self) -> bool:
        return self.outcome.value.startswith("denied_")


class ToolAuditLog:
    def __init__(self, capacity: int = 1000) -> None:
        self._records: deque[AuditRecord] = deque(maxlen=capacity)

    def record(self, entry: AuditRecord) -> None:
        self._records.append(entry)
        metrics.count(TOOL_CALLS, tool=entry.tool, outcome=entry.outcome.value)
        # Metadata only: never arguments or results (NFR-AI-004).
        logger.info(
            "mcp_tool_call",
            extra={
                "assistant": entry.assistant,
                "tool": entry.tool,
                "caller_kind": entry.caller_kind.value if entry.caller_kind else None,
                "outcome": entry.outcome.value,
                "latency_ms": entry.latency_ms,
            },
        )

    @property
    def records(self) -> list[AuditRecord]:
        return list(self._records)

    @property
    def denied(self) -> list[AuditRecord]:
        return [r for r in self._records if r.denied]
