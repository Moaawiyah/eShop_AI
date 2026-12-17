"""Read-only tool registry and MCP server wrapper (ADR-0021, SHOP-066).

* `ToolSpec`: a typed, read-only tool (Pydantic input and output models, required scope).
* `ToolRegistry`: authorizes every call on the server (allow-list and scope, never a model
  decision), validates input, bounds and sanitizes output, audits the outcome.
* `Caller`: who is calling (kind and scopes, no personal data).
* `server.build_mcp_server`: exposes a registry through the official `mcp` SDK. The SDK is
  imported only there (import-linter contract); this package never imports `app.modules`.

Tool outputs are untrusted data for the model: sanitized, length-capped and delimited by the
consumer. Tool definitions live in `app.modules.ai.tools`.
"""

from app.integrations.mcp.audit import AuditRecord, Outcome, ToolAuditLog
from app.integrations.mcp.caller import Caller, CallerKind, Scope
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
from app.integrations.mcp.ratelimit import CallRateLimiter
from app.integrations.mcp.registry import ToolRegistry, ToolResult, TurnCounter
from app.integrations.mcp.sanitize import sanitize_text
from app.integrations.mcp.spec import ToolSpec

__all__ = [
    "AuditRecord",
    "CallRateLimiter",
    "Caller",
    "CallerKind",
    "InsufficientScopeError",
    "Outcome",
    "Scope",
    "ToolAuditLog",
    "ToolCallLimitError",
    "ToolDeniedError",
    "ToolError",
    "ToolFailedError",
    "ToolInputError",
    "ToolNotAllowedError",
    "ToolOutputError",
    "ToolRateLimitedError",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "ToolTimeoutError",
    "TurnCounter",
    "UnknownToolError",
    "sanitize_text",
]
