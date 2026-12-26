"""A body sent in very many tiny pieces costs what its bytes cost, not what its pieces cost."""

from __future__ import annotations

import tracemalloc

import pytest
from starlette.types import Message, Receive, Scope, Send

from app.api.body_limit import MAX_BODY_BYTES, BodyLimitMiddleware

pytestmark = pytest.mark.anyio
SCOPE: Scope = {"type": "http", "method": "POST", "path": "/echo", "headers": []}


def one_byte_messages(total: int, *, then_disconnect: bool = False) -> Receive:
    sent = 0

    async def receive() -> Message:
        nonlocal sent
        if sent == total:
            return {"type": "http.disconnect"}
        sent += 1
        more = then_disconnect or sent < total
        return {"type": "http.request", "body": b"x", "more_body": more}

    return receive


async def run(receive: Receive, reads: int) -> tuple[list[Message], list[Message]]:
    """What the application receives in its first `reads` calls, and what was answered."""
    seen: list[Message] = []
    answered: list[Message] = []

    async def app(scope: Scope, inner: Receive, send: Send) -> None:
        for _ in range(reads):
            seen.append(await inner())

    async def send(message: Message) -> None:
        answered.append(message)

    await BodyLimitMiddleware(app, unlimited=set())(SCOPE, receive, send)
    return seen, answered


async def test_many_tiny_messages_arrive_as_one_without_being_kept() -> None:
    total = 200_000
    tracemalloc.start()
    try:
        seen, _ = await run(one_byte_messages(total), reads=1)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert seen == [{"type": "http.request", "body": b"x" * total, "more_body": False}]
    assert peak < 4 * total  # one object per message would be hundreds of bytes each


async def test_tiny_messages_still_reach_the_limit() -> None:
    seen, answered = await run(one_byte_messages(MAX_BODY_BYTES + 1), reads=1)
    assert seen == []
    assert answered[0]["status"] == 413


async def test_a_disconnect_in_the_middle_of_a_body_is_kept() -> None:
    seen, _ = await run(one_byte_messages(3, then_disconnect=True), reads=2)
    assert seen == [
        {"type": "http.request", "body": b"xxx", "more_body": True},
        {"type": "http.disconnect"},
    ]
