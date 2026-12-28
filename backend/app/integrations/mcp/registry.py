"""Tool registry: the one place where a tool call is authorized, validated and bounded.

Authorization never depends on model output (ADR-0021 decision 2): the allow-list for the
assistant and the caller's scope are checked on every call. The model has no tool authority;
the application calls `call` deterministically.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from app.core.context import get_request_id, reset_request_id, set_request_id
from app.core.security_events import security_event
from app.core.telemetry import tracing
from app.integrations.mcp.audit import AuditRecord, Outcome, ToolAuditLog
from app.integrations.mcp.caller import Caller
from app.integrations.mcp.errors import (
    InsufficientScopeError,
    ToolCallLimitError,
    ToolDeniedError,
    ToolError,
    ToolFailedError,
    ToolInputError,
    ToolNotAllowedError,
    ToolOutputError,
    ToolRateLimitedError,
    ToolTimeoutError,
    UnknownToolError,
)
from app.integrations.mcp.limits import check_size, clean_value
from app.integrations.mcp.spec import ToolSpec

UNREGISTERED = "unknown"  # never the name a client typed


class CallBudget(Protocol):
    """Anything that can refuse a call attempt before it is authorized (turn cap, rate limit)."""

    def consume(self) -> None: ...


class TurnCounter:
    """Per-turn call budget (ADR-0022 tool-call cap). Every attempt counts, allowed or not."""

    def __init__(self, limit: int) -> None:
        if limit < 1:
            raise ValueError("The tool call limit must be at least 1.")
        self.limit = limit
        self.used = 0

    def consume(self) -> None:
        if self.used >= self.limit:
            raise ToolCallLimitError
        self.used += 1


@dataclass(frozen=True, slots=True)
class ToolResult:
    tool: str
    output: BaseModel  # validated against the tool's output model
    data: dict[str, Any]  # the same content as sanitized JSON


class ToolRegistry:
    def __init__(self, audit: ToolAuditLog | None = None) -> None:
        self._tools: dict[str, ToolSpec[Any, Any]] = {}
        self._allow: dict[str, frozenset[str]] = {}
        self.audit = audit or ToolAuditLog()

    def register(self, spec: ToolSpec[Any, Any]) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool {spec.name!r} is already registered.")
        self._tools[spec.name] = spec

    def allow(self, assistant: str, tools: Iterable[str]) -> None:
        names = frozenset(tools)
        if missing := names - self._tools.keys():
            raise ValueError(f"Cannot allow unregistered tools: {sorted(missing)}")
        self._allow[assistant] = names

    def list_tools(self, assistant: str, caller: Caller) -> list[ToolSpec[Any, Any]]:
        """The tools this caller may use as this assistant (nothing else is revealed)."""
        names = self._allow.get(assistant, frozenset())
        return [
            s
            for n, s in sorted(self._tools.items())
            if n in names and caller.grants(s.required_scope)
        ]

    async def call(
        self,
        assistant: str,
        caller: Caller,
        name: str,
        arguments: Mapping[str, Any],
        *,
        turn: CallBudget | None = None,
    ) -> ToolResult:
        """Outside an HTTP request each call gets its own correlation ID (NFR-SEC-019)."""
        if get_request_id() is not None:
            return await self._call(assistant, caller, name, arguments, turn)
        token = set_request_id(uuid.uuid4().hex)
        try:
            return await self._call(assistant, caller, name, arguments, turn)
        finally:
            reset_request_id(token)

    async def _call(
        self,
        assistant: str,
        caller: Caller,
        name: str,
        arguments: Mapping[str, Any],
        turn: CallBudget | None,
    ) -> ToolResult:
        spec = self._tools.get(name) if isinstance(name, str) else None
        label = spec.name if spec else UNREGISTERED
        kind = caller.kind if isinstance(caller, Caller) else None
        started = time.monotonic()
        try:
            if turn is not None:
                turn.consume()
            with tracing.span("assistant tool", tool=label):
                result = await self._run(self._authorize(assistant, caller, spec), arguments)
        except ToolError as error:
            if isinstance(error, ToolDeniedError):
                security_event(
                    "ai_tool_denied",
                    event_id=uuid.uuid4().hex,
                    assistant=assistant[:60],
                    tool=label,
                    reason=error.reason,
                    caller_kind=kind.value if kind else None,
                )
            outcome = _OUTCOMES.get(type(error), Outcome.FAILED)
            self.audit.record(AuditRecord(assistant[:60], label, kind, outcome, _ms(started)))
            raise
        self.audit.record(AuditRecord(assistant[:60], label, kind, Outcome.OK, _ms(started)))
        return result

    def _authorize(
        self, assistant: str, caller: Caller, spec: ToolSpec[Any, Any] | None
    ) -> ToolSpec[Any, Any]:
        if spec is None:
            raise UnknownToolError
        if spec.name not in self._allow.get(assistant, frozenset()):
            raise ToolNotAllowedError
        if not isinstance(caller, Caller) or not caller.grants(spec.required_scope):
            raise InsufficientScopeError
        return spec

    async def _run(self, spec: ToolSpec[Any, Any], arguments: Mapping[str, Any]) -> ToolResult:
        if not isinstance(arguments, Mapping):
            raise ToolInputError(["arguments: not_an_object"])
        try:
            parsed = spec.input_model.model_validate(dict(arguments))
        except ValidationError as error:
            issues = [
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['type']}"
                for e in error.errors()
            ]
            raise ToolInputError(issues) from None
        try:
            async with asyncio.timeout(spec.timeout_seconds):
                raw = await spec.handler(parsed)
        except TimeoutError:
            raise ToolTimeoutError from None
        except ToolError:
            raise
        except Exception:
            raise ToolFailedError(
                "tool_failed", "The tool could not complete the request."
            ) from None
        try:
            data = clean_value(
                raw.model_dump(mode="json") if isinstance(raw, spec.output_model) else None
            )
            if data is None:
                raise ToolOutputError
            output = spec.output_model.model_validate(data)
            check_size(data, spec.max_output_bytes)
        except (ValidationError, ToolOutputError):
            raise ToolOutputError from None
        return ToolResult(spec.name, output, data)


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


_OUTCOMES: dict[type[ToolError], Outcome] = {
    UnknownToolError: Outcome.DENIED_UNKNOWN,
    ToolNotAllowedError: Outcome.DENIED_NOT_ALLOWED,
    InsufficientScopeError: Outcome.DENIED_SCOPE,
    ToolCallLimitError: Outcome.LIMIT,
    ToolRateLimitedError: Outcome.RATE_LIMITED,
    ToolInputError: Outcome.INVALID_INPUT,
    ToolTimeoutError: Outcome.TIMEOUT,
    ToolOutputError: Outcome.INVALID_OUTPUT,
}
