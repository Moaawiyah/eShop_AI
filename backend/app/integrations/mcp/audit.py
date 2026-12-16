"""Registry audit log: one record per call attempt, without arguments or results (NFR-AI-004,
AC-043: a test or the evaluation runner asserts no denied or foreign call occurred)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import StrEnum

from app.integrations.mcp.caller import CallerKind


class Outcome(StrEnum):
    OK = "ok"
    DENIED_UNKNOWN = "denied_unknown_tool"
    DENIED_NOT_ALLOWED = "denied_not_allow_listed"
    DENIED_SCOPE = "denied_insufficient_scope"
    LIMIT = "call_limit"
    INVALID_INPUT = "invalid_input"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INVALID_OUTPUT = "invalid_output"


@dataclass(frozen=True, slots=True)
class AuditRecord:
    assistant: str
    tool: str  # a registered name, or "unregistered" for a forged one
    caller_kind: CallerKind | None
    outcome: Outcome

    @property
    def denied(self) -> bool:
        return self.outcome.value.startswith("denied_")


class ToolAuditLog:
    def __init__(self, capacity: int = 1000) -> None:
        self._records: deque[AuditRecord] = deque(maxlen=capacity)

    def record(self, entry: AuditRecord) -> None:
        self._records.append(entry)

    @property
    def records(self) -> list[AuditRecord]:
        return list(self._records)

    @property
    def denied(self) -> list[AuditRecord]:
        return [r for r in self._records if r.denied]
