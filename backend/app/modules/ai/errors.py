"""Assistant errors: HTTP problems and the internal degradation signal."""

from __future__ import annotations

from app.core.errors import AppError
from app.modules.ai.schemas import FallbackReason


class ConversationNotFoundError(AppError):
    """Unknown, expired and foreign conversations are indistinguishable (no existence oracle)."""

    status_code = 404
    code = "conversation_not_found"
    title = "Conversation not found"

    def __init__(self) -> None:
        super().__init__("This conversation does not exist or has expired. Start a new one.")


class StreamingDisabledError(AppError):
    """The `ai_assistant_streaming` flag is off: clients use the plain POST route."""

    status_code = 404
    code = "streaming_disabled"
    title = "Streaming is not available"

    def __init__(self) -> None:
        super().__init__("Streamed answers are not enabled. Use the regular messages route.")


class MessageTooLongError(AppError):
    status_code = 422
    code = "message_too_long"
    title = "Message too long"

    def __init__(self, limit: int) -> None:
        super().__init__(f"Messages can have at most {limit} characters.")


class AssistantUnavailableError(AppError):
    """The conversation store is unavailable: the caller may retry (never confused with 404)."""

    status_code = 503
    code = "assistant_unavailable"
    title = "Assistant temporarily unavailable"
    headers = {"Retry-After": "5"}  # noqa: RUF012 - read-only class default

    def __init__(self) -> None:
        super().__init__("The assistant could not complete this request. Please try again shortly.")


class ConversationBusyError(AppError):
    """Parallel turns kept overwriting each other's conversation write (SHOP-082): nothing was
    stored for this turn. The client may send it again."""

    status_code = 409
    code = "conversation_busy"
    title = "Conversation busy"
    headers = {"Retry-After": "2"}  # noqa: RUF012 - read-only class default

    def __init__(self) -> None:
        super().__init__("Several messages arrived at once. Please send this one again.")


class AssistantBusyError(AppError):
    """Redis is down and this process is already running its share of keyword searches (or its
    degraded-mode rate is spent): a fast refusal instead of an unbounded queue on PostgreSQL."""

    status_code = 503
    code = "assistant_busy"
    title = "Assistant busy"
    headers = {"Retry-After": "2"}  # noqa: RUF012 - read-only class default

    def __init__(self) -> None:
        super().__init__("The assistant is busy right now. Please try again in a moment.")


class DegradedRateLimitedError(AppError):
    """One client address spent its in-process allowance of keyword searches while Redis is down
    (the shared limiters are unavailable then)."""

    status_code = 429
    code = "rate_limited"
    title = "Too many requests"
    headers = {"Retry-After": "30"}  # noqa: RUF012 - read-only class default

    def __init__(self) -> None:
        super().__init__("You have sent a lot of messages in a short time. Please wait a moment.")


class AssistantDegraded(Exception):  # noqa: N818 - a control-flow signal, not an error type
    """The turn cannot continue with the assistant: answer with the keyword fallback.
    `reason` is the public `fallback_reason`; `code` is a short internal label for logs."""

    def __init__(self, reason: FallbackReason, code: str = "degraded") -> None:
        super().__init__(code)
        self.reason: FallbackReason = reason
        self.code = code
