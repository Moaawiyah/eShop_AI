"""One span per SQL statement, inside a recorded trace only (SHOP-088).

It holds the kind of statement and the time. The text and the parameters stay out: the text can
contain literals, and the parameters are customer data.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, event
from sqlalchemy.engine import Connection, ExceptionContext

from app.core.telemetry import tracing

OPERATIONS = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE", "SET", "TRUNCATE"})
ATTRIBUTE = "_eshop_span"  # on SQLAlchemy's execution context, which lives as long as the statement


def operation_of(statement: str) -> str:
    """The first word when it is a known one, else OTHER."""
    word = statement.lstrip()[:12].split(None, 1)[0].upper() if statement.strip() else ""
    return word if word in OPERATIONS else "OTHER"


def trace_queries(engine: Engine) -> None:
    def before(
        conn: Connection, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        operation = operation_of(statement)
        span = tracing.start(f"postgresql {operation}", db_system="postgresql", operation=operation)
        if span is not tracing.NO_SPAN:
            setattr(context, ATTRIBUTE, span)

    def after(
        conn: Connection, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        span: tracing.Span | None = getattr(context, ATTRIBUTE, None)
        if span is not None:
            span.end()

    def failed(context: ExceptionContext) -> None:
        span: tracing.Span | None = getattr(context.execution_context, ATTRIBUTE, None)
        if span is not None:
            span.fail(type(context.original_exception).__name__)
            span.end()

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "handle_error", failed)
