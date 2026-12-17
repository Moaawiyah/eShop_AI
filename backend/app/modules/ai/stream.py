"""Streams one assistant turn as server-sent events (SHOP-071, ADR-0022 section 5).

The turn runs unchanged in `AssistantService.complete` (same limits, budgets, grounding). The
stream only reports it: fixed `status` labels while it runs and, once the turn has ended with
its validated reply, the cards, the comparison and the reply text in chunks, then `done`.
Nothing a model produced is forwarded before `validate_grounding` has accepted it.

Lifetime: the turn is a separate task. The stream ends on the first of: the reply, the
configured maximum lifetime (`stream_timeout` error event), the client leaving, or an internal
failure (`assistant_error`, no details). Whatever the reason, a turn still running is
cancelled and awaited (shielded, bounded) before the response closes, so the Gatekeeper
reservations are settled and the request-scoped database session is idle when it is released.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

import anyio
from pydantic import BaseModel

from app.modules.ai.progress import Stage, TurnProgress
from app.modules.ai.schemas import AssistantReply
from app.modules.ai.stream_schemas import (
    ERROR_MESSAGES,
    ComparisonData,
    ErrorData,
    MessageData,
    ProductsData,
    StatusData,
    StreamErrorCode,
)

logger = logging.getLogger(__name__)
HEARTBEAT = b": keep-alive\n\n"
POLL_SECONDS = 1.0  # how often a quiet stream checks that the client is still there
CLEANUP_SECONDS = 5.0  # bound on awaiting a cancelled turn (reservation settlement)
CHUNK_CHARS = 40
_WORDS = re.compile(r"\S+\s*|\s+")


@dataclass(frozen=True, slots=True)
class StreamSettings:
    max_seconds: float
    heartbeat_seconds: float
    pacing_seconds: float


def encode(event: str, data: BaseModel) -> bytes:
    """One SSE event. The JSON has no raw newline, so `data:` is always a single line."""
    return f"event: {event}\ndata: {data.model_dump_json()}\n\n".encode()


def chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Slices at word boundaries (about `size` characters) that concatenate to `text`."""
    parts: list[str] = []
    current = ""
    for word in _WORDS.findall(text):
        current += word
        if len(current) >= size:
            parts.append(current)
            current = ""
    if current:
        parts.append(current)
    return parts


def reply_events(reply: AssistantReply) -> list[tuple[str, BaseModel]]:
    """The events that carry a finished, validated reply, in order, ending with `done`."""
    events: list[tuple[str, BaseModel]] = []
    if reply.products:
        events.append(("products", ProductsData(products=reply.products)))
    if reply.comparison is not None:
        events.append(("comparison", ComparisonData(comparison=reply.comparison)))
    events.extend(("message", MessageData(text=part)) for part in chunks(reply.message))
    events.append(("done", reply))
    return events


def _error(code: StreamErrorCode) -> bytes:
    return encode("error", ErrorData(code=code, message=ERROR_MESSAGES[code]))


async def _settle(task: asyncio.Task[AssistantReply]) -> None:
    """Cancel a turn that is still running and wait (shielded, bounded) until it has settled
    its reservations; an exception it ended with is retrieved so it is never reported lost."""
    if not task.done():
        task.cancel()
    with anyio.CancelScope(shield=True), anyio.move_on_after(CLEANUP_SECONDS):
        await asyncio.shield(asyncio.wait({task}, timeout=CLEANUP_SECONDS))
    if not task.done():
        logger.warning("Assistant stream: the turn did not settle in time")
    elif not task.cancelled():
        task.exception()


async def stream_turn(
    turn: Callable[[TurnProgress], Awaitable[AssistantReply]],
    settings: StreamSettings,
    disconnected: Callable[[], Awaitable[bool]],
    *,
    after_turn: Callable[[], Awaitable[None]] | None = None,
    release: Callable[[], Awaitable[None]] | None = None,
    on_turn: Callable[[asyncio.Task[AssistantReply]], None] | None = None,
) -> AsyncIterator[bytes]:
    """Events of one turn. `turn` runs the admitted turn with the given progress; `disconnected`
    tells whether the client has gone (checked while the stream is quiet). `after_turn` runs once
    the turn has ended, before the reply is paced out (it gives the database connection back);
    `release` runs last, whatever ended the stream (it frees the stream slot); `on_turn` receives
    the turn task so the slot can also be freed, after the turn settled, by someone else."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.max_seconds
    progress = TurnProgress()

    async def run() -> AssistantReply:
        try:
            return await turn(progress)
        finally:
            progress.close()  # wakes the stream when the turn ends, however it ends

    task = asyncio.create_task(run())
    if on_turn is not None:
        on_turn(task)  # lets the stream slot wait for this turn before it is freed
    try:
        # Sent at once so proxies and clients see the stream open before any work is done.
        progress.enter("understanding")
        last_write = loop.time()
        sent: Stage | None = None
        while True:
            wait = min(POLL_SECONDS, settings.heartbeat_seconds, deadline - loop.time())
            if wait <= 0:
                progress.cancel_reason = "stream_deadline"
                yield _error("stream_timeout")
                return
            try:
                stage = await asyncio.wait_for(progress.next(), wait)
            except TimeoutError:
                if await disconnected():
                    return
                if loop.time() - last_write >= settings.heartbeat_seconds:
                    last_write = loop.time()
                    yield HEARTBEAT
                continue
            if stage is None:
                break
            if stage != sent:
                sent = stage
                last_write = loop.time()
                yield encode("status", StatusData(stage=stage))
                await _pause(settings.pacing_seconds)
        await _quietly(after_turn)
        try:
            reply = task.result()
        except Exception as error:  # the turn failed past its own fallback: fixed error event
            logger.warning("Assistant stream: the turn failed (%s)", type(error).__name__)
            yield _error("assistant_error")
            return
        for name, data in reply_events(reply):
            if loop.time() >= deadline:
                progress.cancel_reason = "stream_deadline"
                yield _error("stream_timeout")
                return
            yield encode(name, data)
            if name != "done":
                await _pause(settings.pacing_seconds)
    finally:
        await _settle(task)
        await _quietly(release, shield=True)


async def _quietly(hook: Callable[[], Awaitable[None]] | None, *, shield: bool = False) -> None:
    """Run a cleanup hook; its failure is logged by type and never reaches the client."""
    if hook is None:
        return
    try:
        if shield:
            with anyio.CancelScope(shield=True):
                await hook()
        else:
            await hook()
    except Exception as error:
        logger.warning("Assistant stream cleanup failed (%s)", type(error).__name__)


async def _pause(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)
