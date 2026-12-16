"""Fallback execution for denied calls (AC-046: fallback applied, no provider call)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

from app.core.settings_gatekeeper import FallbackKind

__all__ = ["FallbackKind", "FallbackUnavailableError", "apply_fallback"]


class FallbackUnavailableError(Exception):
    """A call was denied and the caller registered no handler for the policy's fallback."""


async def apply_fallback[T](
    fallback: str | None, handlers: Mapping[FallbackKind, Callable[[], Awaitable[T]]]
) -> T:
    """Run the handler for a denied decision's fallback hint.

    Typical use: `except PolicyDeniedError as denied: return await apply_fallback(
    denied.fallback, {FallbackKind.CACHED: read_cache, FallbackKind.SKIP: empty})`.
    """
    try:
        kind = FallbackKind(fallback) if fallback else None
    except ValueError:
        kind = None
    handler = handlers.get(kind) if kind else None
    if handler is None:
        raise FallbackUnavailableError("no handler registered for the denial's fallback")
    return await handler()
