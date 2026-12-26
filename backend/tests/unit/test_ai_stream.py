"""The streaming core (SHOP-071): chunking, encoding, lifetime, heartbeats, disconnects and
settlement of a turn that is cancelled. Turns here are fakes; the API tests use the real graph."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

import pytest
from pydantic import TypeAdapter

from app.modules.ai import stream as stream_module
from app.modules.ai.progress import NODE_STAGES, STAGES, TurnProgress
from app.modules.ai.schemas import AssistantProduct, AssistantReply
from app.modules.ai.stream import (
    HEARTBEAT,
    StreamSettings,
    chunks,
    encode,
    reply_events,
    stream_turn,
)
from app.modules.ai.stream_schemas import (
    ERROR_MESSAGES,
    AssistantStreamEvent,
    MessageData,
    StatusData,
)

pytestmark = pytest.mark.anyio
SETTINGS = StreamSettings(max_seconds=5, heartbeat_seconds=0.1, pacing_seconds=0)
EVENT_SCHEMA = TypeAdapter(AssistantStreamEvent)
TEXT = "A balanced pick with a bright screen and long battery life, ideal for editing video."


def product() -> AssistantProduct:
    return AssistantProduct(
        product_id=1, slug="a-1", name="A", brand="B", category_slug="c", price_cents=100,
        list_price_cents=None, availability="in_stock", image_url=None, rating_average=None,
        rating_count=0, reason="In stock.",
    )  # fmt: skip


def reply(message: str = TEXT, *, products: bool = True) -> AssistantReply:
    return AssistantReply(
        conversation_id="conv-12345678", mode="assistant", intent="recommend", message=message,
        products=[product()] if products else [], comparison=None, notice=None,
        fallback_reason=None, budget_cents=None, min_budget_cents=None, suggestions=[],
    )  # fmt: skip


async def never() -> bool:
    return False


async def collect(events: AsyncIterator[bytes]) -> bytes:
    return b"".join([chunk async for chunk in events])


def parse(raw: bytes) -> list[tuple[str, dict[str, object]]]:
    blocks = [b for b in raw.decode().split("\n\n") if b and not b.startswith(":")]
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in blocks]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "one",
        TEXT,
        "word " * 200,
        "x" * 500,  # a single unbroken word is never split (the chunk is just long)
        "line one\n\nline two\r\n  spaces   and\ttabs ",
        "unicode ünï \u2028 \u2029 snow \u2603 emoji \U0001f600 end",
    ],
)
def test_chunks_concatenate_to_exactly_the_text(text: str) -> None:
    parts = chunks(text)
    assert "".join(parts) == text
    assert all(parts)  # no empty chunk
    if len(text) > 40 and " " in text:
        assert len(parts) > 1
        assert all(len(p) < 40 + 40 for p in parts)  # roughly the configured size


def test_the_number_of_chunks_of_the_longest_reply_is_bounded() -> None:
    assert len(chunks("word " * 400)) <= 55  # 2,000 characters at about 40 per chunk


@pytest.mark.parametrize("text", ["a\nb", "tab\there", 'quote " and \\', "\u2028\u2029", "\r\n"])
def test_an_event_is_always_one_data_line(text: str) -> None:
    raw = encode("message", MessageData(text=text)).decode()
    lines = raw.split("\n")
    assert len(lines) == 4
    assert lines[0] == "event: message"
    assert lines[1].startswith("data: ")
    assert lines[2] == ""
    assert lines[3] == ""
    assert json.loads(lines[1][6:]) == {"text": text}
    assert "\r" not in raw  # CR would also end an SSE line


def test_reply_events_are_ordered_and_omit_what_is_empty() -> None:
    names = [n for n, _ in reply_events(reply())]
    assert names[0] == "products"
    assert names[-1] == "done"
    assert names.count("message") >= 2
    bare = [n for n, _ in reply_events(reply("Hi.", products=False))]
    assert bare == ["message", "done"]
    assert [n for n, _ in reply_events(reply("", products=False))] == ["done"]


def test_every_stage_label_is_fixed_and_the_nodes_map_to_them() -> None:
    assert set(STAGES) == {"understanding", "searching", "comparing", "writing"}
    assert set(NODE_STAGES.values()) <= set(STAGES)
    assert NODE_STAGES["explain"] == "writing"
    assert NODE_STAGES["search"] == "searching"


async def test_progress_drops_repeats_and_closes() -> None:
    progress = TurnProgress()
    for stage in ("understanding", "understanding", "searching", "understanding"):
        progress.enter(stage)  # type: ignore[arg-type]
    progress.close()
    seen = [await progress.next() for _ in range(4)]
    assert seen == ["understanding", "searching", "understanding", None]


async def test_a_turn_streams_status_content_and_done_in_order() -> None:
    async def turn(progress: TurnProgress) -> AssistantReply:
        progress.enter("searching")
        progress.enter("writing")
        return reply()

    raw = await collect(stream_turn(turn, SETTINGS, never))
    events = parse(raw)
    for name, data in events:
        EVENT_SCHEMA.validate_python({"event": name, "data": data})
    names = [n for n, _ in events]
    assert names[:3] == ["status"] * 3
    assert names[3] == "products"
    assert names[-1] == "done"
    assert [d["stage"] for n, d in events if n == "status"] == [
        "understanding",
        "searching",
        "writing",
    ]
    assert "".join(str(d["text"]) for n, d in events if n == "message") == TEXT


async def test_a_quiet_turn_gets_heartbeats_and_still_finishes() -> None:
    async def turn(_: TurnProgress) -> AssistantReply:
        await asyncio.sleep(0.45)
        return reply()

    raw = await collect(stream_turn(turn, SETTINGS, never))
    assert raw.count(HEARTBEAT) >= 2
    assert parse(raw)[-1][0] == "done"


async def test_the_stream_lifetime_cancels_the_turn_and_ends_with_a_fixed_error() -> None:
    state = {"cancelled": False, "reason": ""}

    async def turn(progress: TurnProgress) -> AssistantReply:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            state["cancelled"], state["reason"] = True, progress.cancel_reason
            raise
        return reply()

    short = StreamSettings(max_seconds=0.3, heartbeat_seconds=0.1, pacing_seconds=0)
    events = parse(await collect(stream_turn(turn, short, never)))
    assert [n for n, _ in events] == ["status", "error"]
    assert events[-1][1] == {
        "code": "stream_timeout",
        "message": ERROR_MESSAGES["stream_timeout"],
    }
    assert state == {"cancelled": True, "reason": "stream_deadline"}


async def test_the_lifetime_also_bounds_the_delivery_of_a_finished_reply() -> None:
    async def turn(_: TurnProgress) -> AssistantReply:
        return reply("word " * 300)

    slow = StreamSettings(max_seconds=0.3, heartbeat_seconds=0.1, pacing_seconds=0.05)
    events = parse(await collect(stream_turn(turn, slow, never)))
    assert events[-1][0] == "error"
    assert "done" not in [n for n, _ in events]


async def test_a_client_that_left_is_noticed_and_the_turn_is_cancelled_and_awaited() -> None:
    state = {"cancelled": False, "settled": False}

    async def turn(_: TurnProgress) -> AssistantReply:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(0.05)  # settling takes a moment: the stream must wait for it
            state["settled"] = True
            raise
        return reply()

    async def gone() -> bool:
        return True

    raw = await collect(stream_turn(turn, SETTINGS, gone))
    assert [n for n, _ in parse(raw)] == ["status"]
    assert state["settled"]  # awaited before the generator finished


async def test_closing_the_stream_cancels_a_running_turn() -> None:
    entered, settled = asyncio.Event(), asyncio.Event()

    async def turn(_: TurnProgress) -> AssistantReply:
        entered.set()
        try:
            await asyncio.sleep(60)
        finally:
            settled.set()
        return reply()

    events = stream_turn(turn, SETTINGS, never)
    assert (await anext(events)).startswith(b"event: status")
    await entered.wait()
    await events.aclose()  # what happens when the server drops the response
    assert settled.is_set()


async def test_cancelling_the_streaming_task_cancels_the_turn() -> None:
    settled = asyncio.Event()

    async def turn(_: TurnProgress) -> AssistantReply:
        try:
            await asyncio.sleep(60)
        finally:
            settled.set()
        return reply()

    task = asyncio.create_task(collect(stream_turn(turn, SETTINGS, never)))
    await asyncio.sleep(0.15)
    task.cancel()  # Starlette cancels the response task when the client disconnects
    with pytest.raises(asyncio.CancelledError):
        await task
    assert settled.is_set()


async def test_a_failing_turn_ends_with_a_fixed_error_and_no_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def turn(_: TurnProgress) -> AssistantReply:
        raise RuntimeError("secret detail postgres://u:p@h")

    with caplog.at_level(logging.WARNING):
        raw = await collect(stream_turn(turn, SETTINGS, never))
    events = parse(raw)
    assert events[-1] == (
        "error",
        {"code": "assistant_error", "message": ERROR_MESSAGES["assistant_error"]},
    )
    assert b"secret" not in raw
    assert "secret" not in caplog.text


async def test_a_turn_that_ignores_cancellation_cannot_hold_the_response_forever(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(stream_module, "CLEANUP_SECONDS", 0.2)
    release = asyncio.Event()

    async def stubborn(_: TurnProgress) -> AssistantReply:
        while not release.is_set():
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                continue  # misbehaving: swallows the cancellation
        return reply()

    async def gone() -> bool:
        return True

    with caplog.at_level(logging.WARNING):
        raw = await asyncio.wait_for(collect(stream_turn(stubborn, SETTINGS, gone)), 5)
    release.set()
    assert parse(raw)[0][0] == "status"
    assert "did not settle" in caplog.text


def test_status_events_carry_only_the_label() -> None:
    raw = encode("status", StatusData(stage="writing")).decode()
    assert raw == 'event: status\ndata: {"stage":"writing"}\n\n'
    with pytest.raises(ValueError, match="stage"):
        StatusData(stage="thinking about your credit card")  # type: ignore[arg-type]


async def test_hooks_run_after_the_turn_and_at_the_very_end_even_when_the_client_leaves() -> None:
    order: list[str] = []

    async def turn(_: TurnProgress) -> AssistantReply:
        order.append("turn")
        return reply()

    async def after_turn() -> None:
        order.append("after_turn")

    async def release() -> None:
        order.append("release")

    paced = StreamSettings(max_seconds=5, heartbeat_seconds=0.1, pacing_seconds=0.01)
    events = stream_turn(turn, paced, never, after_turn=after_turn, release=release)
    await anext(events)
    async for _ in events:
        if order[-1] == "release":  # pragma: no cover - release must not come early
            break
    assert order == ["turn", "after_turn", "release"]

    order.clear()
    stream = stream_turn(turn, paced, never, after_turn=after_turn, release=release)
    await anext(stream)
    await stream.aclose()  # the client left mid-stream
    assert order[-1] == "release"


async def test_a_failing_cleanup_hook_is_logged_by_type_and_never_reaches_the_client(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def turn(_: TurnProgress) -> AssistantReply:
        return reply()

    async def broken() -> None:
        raise RuntimeError("secret connection detail")

    with caplog.at_level(logging.WARNING):
        raw = await collect(stream_turn(turn, SETTINGS, never, after_turn=broken, release=broken))
    assert parse(raw)[-1][0] == "done"
    assert "secret" not in caplog.text
    assert "RuntimeError" in caplog.text
