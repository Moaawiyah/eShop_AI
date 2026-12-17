"""Typed tool errors. Messages are safe to show to a client: they never echo input values,
internal details, SQL or credentials."""

from __future__ import annotations


class ToolError(Exception):
    code = "tool_error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)
        self.public_message = message or "The tool call failed."


class ToolDeniedError(ToolError):
    """Authorization failed (logged as the `ai_tool_denied` security event)."""

    code = "tool_denied"
    reason = "denied"

    def __init__(self) -> None:
        super().__init__("The tool call is not permitted.")


class UnknownToolError(ToolDeniedError):
    code = "unknown_tool"
    reason = "unknown_tool"


class ToolNotAllowedError(ToolDeniedError):
    code = "tool_not_allowed"
    reason = "not_allow_listed"


class InsufficientScopeError(ToolDeniedError):
    code = "insufficient_scope"
    reason = "insufficient_scope"


class ToolInputError(ToolError):
    """Arguments failed schema validation; `issues` hold field locations and rule names only."""

    code = "invalid_input"

    def __init__(self, issues: list[str]) -> None:
        super().__init__("Invalid tool arguments: " + "; ".join(issues[:10]))
        self.issues = issues


class ToolCallLimitError(ToolError):
    code = "tool_call_limit"

    def __init__(self) -> None:
        super().__init__("The per-turn tool call limit was reached.")


class ToolRateLimitedError(ToolError):
    """The per-process call rate was exceeded (external MCP access, SHOP-073)."""

    code = "rate_limited"

    def __init__(self) -> None:
        super().__init__("Too many tool calls; retry in a moment.")


class ToolTimeoutError(ToolError):
    code = "tool_timeout"

    def __init__(self) -> None:
        super().__init__("The tool took too long.")


class ToolOutputError(ToolError):
    """The result broke its schema or exceeded the size cap and was withheld."""

    code = "invalid_output"

    def __init__(self) -> None:
        super().__init__("The tool result was withheld.")


class ToolFailedError(ToolError):
    """A handler's expected, safe failure (for example an unknown product)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
