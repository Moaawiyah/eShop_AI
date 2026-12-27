"""Reporting what a request or job did: `span` and `start` (see the package docstring).

A trace begins only at a root (an HTTP request or a job). Every other span needs a sampled trace
around it, so nothing is created for background polling or when the trace was not sampled.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol

AttributeValue = str | int | float | bool


class Span(Protocol):
    def set(self, **attributes: AttributeValue) -> None:
        """Add attributes; the names are the keys of `catalog.SPAN_ATTRIBUTES`."""

    def rename(self, name: str) -> None: ...

    def fail(self, error: str) -> None:
        """Mark as failed; `error` is a type name, never a message."""

    def end(self) -> None: ...


class Tracer(Protocol):
    def root(
        self, name: str, parent: str | None, attributes: dict[str, AttributeValue]
    ) -> AbstractContextManager[Span]: ...

    def child(
        self, name: str, attributes: dict[str, AttributeValue]
    ) -> AbstractContextManager[Span]: ...

    def start(self, name: str, attributes: dict[str, AttributeValue]) -> Span: ...

    def trace_id(self) -> str | None: ...

    def context(self) -> str | None: ...


class NoSpan:
    def set(self, **attributes: AttributeValue) -> None:
        return None

    def rename(self, name: str) -> None:
        return None

    def fail(self, error: str) -> None:
        return None

    def end(self) -> None:
        return None


NO_SPAN: Span = NoSpan()


@contextmanager
def _nothing() -> Iterator[Span]:
    yield NO_SPAN


class NoTracer:
    def root(
        self, name: str, parent: str | None, attributes: dict[str, AttributeValue]
    ) -> AbstractContextManager[Span]:
        return _nothing()

    def child(
        self, name: str, attributes: dict[str, AttributeValue]
    ) -> AbstractContextManager[Span]:
        return _nothing()

    def start(self, name: str, attributes: dict[str, AttributeValue]) -> Span:
        return NO_SPAN

    def trace_id(self) -> str | None:
        return None

    def context(self) -> str | None:
        return None


_OFF: Tracer = NoTracer()
_current: Tracer = _OFF


def use(tracer: Tracer | None) -> None:
    """Install the process's implementation; None turns tracing off."""
    global _current
    _current = tracer or _OFF


def current() -> Tracer:
    return _current


def enabled() -> bool:
    return _current is not _OFF


def root(
    name: str, /, parent: str | None = None, **attributes: AttributeValue
) -> AbstractContextManager[Span]:
    """Begin a trace, or continue the one whose `context()` is `parent`."""
    return _current.root(name, parent, attributes)


def span(name: str, /, **attributes: AttributeValue) -> AbstractContextManager[Span]:
    """A step of the current trace. An exception marks it as failed with the type name only."""
    return _current.child(name, attributes)


def start(name: str, /, **attributes: AttributeValue) -> Span:
    """Like `span` for code that cannot use `with`; the caller ends it."""
    return _current.start(name, attributes)


def trace_id() -> str | None:
    """The ID of the current trace when it is recorded, for log lines."""
    return _current.trace_id()


def context() -> str | None:
    """What a job needs to continue the current trace (W3C `traceparent`); None without one."""
    return _current.context()
