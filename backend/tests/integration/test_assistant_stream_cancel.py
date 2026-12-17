"""Cancellation, deadlines and budget settlement of streamed turns (SHOP-071, ADR-0022 5-6).

A client that leaves cancels the turn; a provider call already sent is charged its reserved
estimate (fail closed) and nothing stays reserved; no conversation state is written for a turn
that did not finish; no task outlives the request. The disconnects are real ASGI disconnects."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.redis import redis_key
from app.integrations.llm.mock import MockLlm
from app.integrations.llm.models import LlmRequest
from app.integrations.llm.validation import estimate_input_tokens
from app.modules.ai.requester import Requester
from app.modules.ai.stream_slots import StreamSlots
from app.modules.auth.sessions import hash_token
from tests.conftest import LogCapture
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_stream_support import LiveStream, live_stream, stream, stream_app
from tests.integration.assistant_support import observe, second_client, with_provider
from tests.integration.auth_support import CsrfClient, random_ip

pytestmark = pytest.mark.anyio
QUERY = "I need a laptop for video editing under $1,500"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and budgets need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


class GateMock(MockLlm):
    """The deterministic mock, but calls number `block_from` and up wait for `gate`."""

    def __init__(self, block_from: int = 1) -> None:
        super().__init__()
        self.block_from, self.gate = block_from, asyncio.Event()
        self.requests: list[LlmRequest] = []

    async def complete(self, request: LlmRequest):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        if len(self.requests) >= self.block_from:
            await self.gate.wait()
        return await super().complete(request)

    async def in_flight(self, count: int, seconds: float = 10) -> None:
        async with asyncio.timeout(seconds):
            while len(self.requests) < count:  # noqa: ASYNC110 - polls another task's state
                await asyncio.sleep(0.01)


def estimate(request: LlmRequest) -> int:
    """What `GatekeptLlm` reserves for a call (tokens), and charges if it is cancelled."""
    return (
        estimate_input_tokens(request.system, request.messages, request.schema)
        + request.max_output_tokens
    )


async def session_tokens(app: FastAPI, client: CsrfClient, ip: str) -> int:
    """Tokens the Gatekeeper has booked for this client's session (reserved or settled)."""
    session = hash_token(client.cookies["eshop_session"])
    key = Requester.of(session, ip, None).budget_key
    digest = hashlib.sha256(key.encode()).hexdigest()[:32]
    value = await app.state.redis.client.get(redis_key("gk", "ai", "mock", "session", digest))
    return int(value or 0)


def only_baseline_tasks(baseline: set[asyncio.Task[Any]]) -> list[str]:
    """Names of turn or stream tasks still alive that did not exist before the test."""
    now = asyncio.all_tasks() - baseline - {asyncio.current_task()}
    names = [t.get_coro().__qualname__ for t in now if not t.done()]  # type: ignore[union-attr]
    return [n for n in names if any(w in n for w in ("complete", "stream", "run", "answer"))]


async def test_a_disconnect_cancels_the_turn_and_settles_the_reserved_tokens(
    database_settings: Settings, catalog: None
) -> None:
    baseline, ip = asyncio.all_tasks(), random_ip()
    provider = GateMock()
    async with stream_app(database_settings, provider=provider) as (app, client, _):
        metas = observe(app)
        async with live_stream(app, client, QUERY, ip) as live:
            await provider.in_flight(1)  # the provider call is sent and waiting
            await live.until("status")
            reserved = await session_tokens(app, client, ip)
            assert reserved == estimate(provider.requests[0])  # held while in flight
            live.disconnect()
            await live.wait()
        assert [n for n in live.parsed.names if n != "status"] == []  # nothing else was sent
        # Fail closed: a call that may have reached the provider is charged its estimate; the
        # reservation is settled (once), not held and not refunded.
        assert await session_tokens(app, client, ip) == estimate(provider.requests[0])
        assert [(m.outcome, m.streamed, m.error_class) for m in metas] == [
            ("cancelled", True, "client_disconnect")
        ]
        assert (metas[0].llm_calls, metas[0].mode) == (1, "cancelled")
    assert only_baseline_tasks(set(baseline)) == []


async def test_a_cancelled_turn_writes_no_conversation_state(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    provider = GateMock(block_from=4)  # turn one (2 calls) and turn two's intent pass
    provider.gate.set()
    async with stream_app(database_settings, provider=provider) as (app, client, _):
        first = (await stream(client, QUERY)).text
        cid = first.split('"conversation_id":"')[1].split('"')[0]
        store = app.state.assistant.conversations
        session = hash_token(client.cookies["eshop_session"])
        before = await store.load(session, cid)
        assert before is not None
        assert len(before.exchanges) == 1
        provider.gate.clear()
        async with live_stream(app, client, "a cheaper one", ip, cid) as live:
            await provider.in_flight(4)
            live.disconnect()
            await live.wait()
        after = await store.load(session, cid)
    assert after is not None
    assert after.exchanges == before.exchanges  # the cancelled turn left no trace
    assert after.shown == before.shown
    assert after.last_intent == before.last_intent


async def test_a_turn_that_finished_is_stored_whole_even_if_the_client_left_at_the_end(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    async with stream_app(database_settings, ai_stream_pacing_ms=200) as (app, client, _llm):
        metas = observe(app)
        async with live_stream(app, client, QUERY, ip) as live:
            await live.until("status")
            while not metas:  # the turn is over; the reply is still being paced out  # noqa: ASYNC110 - polls another task's state
                await asyncio.sleep(0.01)
            live.disconnect()
            await live.wait()
        assert [m.outcome for m in metas] == [None]  # completed: not reported as cancelled
        assert metas[0].mode == "assistant"
        assert "done" not in live.parsed.names
        session = hash_token(client.cookies["eshop_session"])
        stored = await app.state.assistant.conversations.load(session, metas[0].conversation_id)
    assert stored is not None
    assert len(stored.exchanges) == 1
    assert stored.shown  # and what follow-ups refer to


async def test_the_stream_lifetime_is_a_hard_cap(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    provider = GateMock()
    # `model_copy` skips validation, so a one second cap can be tested.
    async with stream_app(
        database_settings, provider=provider, ai_stream_max_seconds=1, ai_stream_heartbeat_seconds=1
    ) as (app, client, _):
        metas = observe(app)
        async with live_stream(app, client, QUERY, ip) as live:
            await live.wait()  # the server ends it, the client never left
        sse = live.parsed
        assert sse.names[-1] == "error"
        assert "done" not in sse.names
        assert sse.data("error")[0]["code"] == "stream_timeout"
        assert [(m.outcome, m.error_class) for m in metas] == [("cancelled", "stream_deadline")]
        assert await session_tokens(app, client, ip) == estimate(provider.requests[0])


async def test_a_quiet_stream_sends_heartbeats(database_settings: Settings, catalog: None) -> None:
    ip = random_ip()
    provider = GateMock()
    async with (
        stream_app(
            database_settings,
            provider=provider,
            ai_stream_max_seconds=20,
            ai_stream_heartbeat_seconds=1,
        ) as (app, client, _),
        live_stream(app, client, QUERY, ip) as live,
    ):
        await provider.in_flight(1)
        async with asyncio.timeout(10):
            while len(live.parsed.comments) < 2:  # noqa: ASYNC110 - polls another task's state
                await asyncio.sleep(0.05)
        provider.gate.set()
        await live.wait()
    assert set(live.parsed.comments) == {": keep-alive"}
    assert live.parsed.names[-1] == "done"  # heartbeats never replace or reorder events


async def test_concurrent_streams_that_are_cancelled_leak_no_budget(
    database_settings: Settings, catalog: None
) -> None:
    baseline, ip = asyncio.all_tasks(), random_ip()
    provider = GateMock()
    total, leaving = 8, 4
    async with stream_app(
        database_settings, provider=provider, ai_stream_max_per_session=20, ai_stream_max_per_ip=100
    ) as (app, client, _):
        metas = observe(app)
        contexts = [live_stream(app, client, QUERY, ip) for _ in range(total)]
        streams: list[LiveStream] = [await context.__aenter__() for context in contexts]
        await provider.in_flight(total)  # all eight provider calls are in flight
        assert await session_tokens(app, client, ip) == sum(estimate(r) for r in provider.requests)
        for live in streams[:leaving]:
            live.disconnect()
        await asyncio.gather(*(live.wait() for live in streams[:leaving]))
        provider.gate.set()  # the others finish normally (two provider calls each)
        await asyncio.gather(*(live.wait() for live in streams[leaving:]))
        for context in contexts:
            await context.__aexit__(None, None, None)
        done = [m for m in metas if m.outcome is None]
        cancelled = [m for m in metas if m.outcome == "cancelled"]
        assert (len(done), len(cancelled)) == (total - leaving, leaving)
        first_calls = provider.requests[:total]  # every stream's first call was reserved
        expected = (
            sum(m.usage.total for m in done)  # completed turns: actual usage of both calls
            + sum(estimate(r) for r in first_calls) * leaving // total  # cancelled: the estimate
        )
        # Every first call has the same prompt, hence the same estimate.
        assert len({estimate(r) for r in first_calls}) == 1
        assert await session_tokens(app, client, ip) == expected
        assert all(live.parsed.names[-1] == "done" for live in streams[leaving:])
    assert only_baseline_tasks(set(baseline)) == []


async def test_a_new_stream_after_a_cancelled_one_is_served_normally(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    provider = GateMock()
    async with stream_app(database_settings) as (app, client, _):
        with_provider(app, provider)
        async with live_stream(app, client, QUERY, ip) as live:
            await provider.in_flight(1)
            live.disconnect()
            await live.wait()
        provider.gate.set()
        again = await stream(client, QUERY)
    assert again.status_code == 200
    assert '"event"' not in again.text
    assert again.text.rstrip().endswith("}")
    assert "event: done" in again.text


async def test_streamed_and_cancelled_turns_log_one_content_free_event_each(
    database_settings: Settings, catalog: None, log_capture: LogCapture
) -> None:
    email, ip = "ada.stream@example.com", random_ip()
    provider = GateMock(block_from=3)
    provider.gate.set()
    async with stream_app(database_settings, provider=provider) as (app, client, _):
        done = (await stream(client, f"I am {email}, a laptop under $1,500")).text
        canary = app.state.assistant.canary
        provider.gate.clear()
        async with live_stream(app, client, f"{email} a cheaper laptop", ip) as live:
            await provider.in_flight(3)
            live.disconnect()
            await live.wait()
    ok, cancelled = [r for r in log_capture.records if r["event"] == "ai_turn"]
    assert (ok["outcome"], ok["streamed"], ok["error_class"]) == ("ok", True, None)
    assert (cancelled["outcome"], cancelled["streamed"]) == ("cancelled", True)
    assert cancelled["error_class"] == "client_disconnect"
    assert set(cancelled) == set(ok)  # the same allow-listed fields, nothing extra
    assert cancelled["llm_calls"] == 1
    assert cancelled["usage_in"] == 0
    assert "Lumora" in done  # the reply had content; none of it is in the logs
    for secret in (email, "ada.stream", canary, "Lumora", "Vexel", "a cheaper laptop"):
        assert secret not in log_capture.text


async def slot_counters(app: FastAPI, client: CsrfClient, ip: str) -> tuple[int, int]:
    """The open streams booked for this client's session and for its address."""
    session = hash_token(client.cookies["eshop_session"])
    who = Requester.of(session, ip, None)
    redis = app.state.redis.client
    counts = [
        await redis.zcard(StreamSlots._key(kind, key))
        for kind, key in (("session", who.budget_key), ("ip", who.ip_key))
    ]
    return counts[0], counts[1]


async def test_the_session_stream_cap_refuses_before_charging_anything_and_is_released(
    database_settings: Settings, catalog: None
) -> None:
    ip, provider = random_ip(), GateMock()
    async with stream_app(
        database_settings,
        provider=provider,
        ai_stream_max_per_session=2,
        rate_limit_assistant_per_session_per_hour=3,
    ) as (app, client, _):
        first = live_stream(app, client, QUERY, ip)
        second = live_stream(app, client, QUERY, ip)
        one, two = await first.__aenter__(), await second.__aenter__()
        await provider.in_flight(2)
        assert await slot_counters(app, client, ip) == (2, 2)
        ttl = await app.state.redis.client.pttl(
            StreamSlots._key(
                "session",
                Requester.of(hash_token(client.cookies["eshop_session"]), ip, None).budget_key,
            )
        )
        assert 0 < ttl <= 165_000  # a slot never released frees itself (150 s + 5 s + 10 s)

        refused = await stream(client, QUERY)  # a third open stream
        assert refused.status_code == 429
        assert refused.json()["code"] == "too_many_streams"
        assert refused.headers["retry-after"] == "5"
        assert refused.headers["content-type"].startswith("application/problem+json")
        assert len(provider.requests) == 2  # nothing reached the provider
        assert await slot_counters(app, client, ip) == (2, 2)  # the refusal holds no slot

        one.disconnect()
        two.disconnect()
        await asyncio.gather(one.wait(), two.wait())
        await first.__aexit__(None, None, None)
        await second.__aexit__(None, None, None)
        assert await slot_counters(app, client, ip) == (0, 0)  # released on disconnect
        provider.gate.set()
        # The refusal was free: this is the third counted request of the hour, not the fourth.
        assert (await stream(client, QUERY)).status_code == 200
        assert await slot_counters(app, client, ip) == (0, 0)  # released on completion
        assert (await stream(client, QUERY)).status_code == 429  # now the hourly limit applies
        assert (await stream(client, QUERY)).json()["code"] == "rate_limited"


async def test_the_address_stream_cap_spans_sessions(
    database_settings: Settings, catalog: None
) -> None:
    ip, provider = random_ip(), GateMock()
    async with (
        stream_app(
            database_settings,
            provider=provider,
            ai_stream_max_per_session=2,
            ai_stream_max_per_ip=2,
        ) as (app, _client, _),
        second_client(app, ip) as a,
        second_client(app, ip) as b,
        second_client(app, ip) as c,
        second_client(app, random_ip()) as elsewhere,
    ):
        first, second = live_stream(app, a, QUERY, ip), live_stream(app, b, QUERY, ip)
        one, two = await first.__aenter__(), await second.__aenter__()
        await provider.in_flight(2)
        refused = await stream(c, QUERY)  # a third session from the same address
        assert (refused.status_code, refused.json()["code"]) == (429, "too_many_streams")
        provider.gate.set()
        assert (await stream(elsewhere, QUERY)).status_code == 200  # other address: fine
        await asyncio.gather(one.wait(), two.wait())
        await first.__aexit__(None, None, None)
        await second.__aexit__(None, None, None)
        assert (await stream(c, QUERY)).status_code == 200  # slots came back


async def test_a_refused_admission_does_not_leak_a_stream_slot(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    async with stream_app(
        database_settings,
        ai_stream_max_per_session=1,
        ai_stream_max_per_ip=1,
        ai_max_message_chars=50,
    ) as (app, client, _):
        assert (await stream(client, "x" * 51)).status_code == 422
        assert (await stream(client, "a laptop", "unknown-id-12345")).status_code == 404
        assert await slot_counters(app, client, ip) == (0, 0)
        assert (await stream(client, "a laptop")).status_code == 200


async def test_the_database_connection_is_released_before_the_paced_tail(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    async with stream_app(database_settings, ai_stream_pacing_ms=300) as (app, client, _):
        metas = observe(app)
        async with live_stream(app, client, QUERY, ip) as live:
            async with asyncio.timeout(10):
                while not metas:  # noqa: ASYNC110 - polls another task's state
                    await asyncio.sleep(0.01)
            pool = app.state.database.engine.pool
            async with asyncio.timeout(2):  # the turn just ended; the tail takes ~2 s
                while pool.checkedout():  # noqa: ASYNC110 - polls another task's state
                    await asyncio.sleep(0.01)
            assert not live.finished  # the connection is back while the reply is still paced out
            await live.wait()
        assert live.parsed.names[-1] == "done"


async def test_a_body_that_never_reaches_its_own_cleanup_still_releases_the_slot(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The response's background task frees the slot when the generator is cancelled before its
    `finally` (here: during its first await), which is what a client that leaves early does."""
    from app.modules.ai import router as router_module

    async def slow_start(*_args: Any, **_kwargs: Any) -> Any:
        await asyncio.sleep(30)  # cancelled here, before any try or finally of the real stream
        yield b""

    monkeypatch.setattr(router_module, "stream_turn", slow_start)
    ip = random_ip()
    async with stream_app(database_settings) as (app, client, _):
        async with live_stream(app, client, QUERY, ip) as live:
            async with asyncio.timeout(5):
                while await slot_counters(app, client, ip) != (1, 1):  # noqa: ASYNC110 - polls another task's state
                    await asyncio.sleep(0.01)
            live.disconnect()
            await live.wait()
        assert await slot_counters(app, client, ip) == (0, 0)


class SlowCancelMock(MockLlm):
    """Blocks in the provider call; cancelling it takes `cleanup` seconds (settling work).
    Tracks the calls in flight, including the time spent settling."""

    def __init__(self, cleanup: float = 0.4) -> None:
        super().__init__()
        self.cleanup, self.active, self.max_active, self.cleaned = cleanup, 0, 0, 0
        self.entered = 0

    async def complete(self, request: LlmRequest):  # type: ignore[no-untyped-def]
        self.entered += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(self.cleanup)
            self.cleaned += 1
            raise
        finally:
            self.active -= 1
        return await super().complete(request)


async def test_the_slot_is_held_until_the_cancelled_turn_has_settled(
    database_settings: Settings, catalog: None
) -> None:
    ip, provider = random_ip(), SlowCancelMock(cleanup=0.5)
    async with (
        stream_app(database_settings, provider=provider) as (app, client, _),
        live_stream(app, client, QUERY, ip) as live,
    ):
        async with asyncio.timeout(5):
            while not provider.entered:  # noqa: ASYNC110 - polls another task's state
                await asyncio.sleep(0.01)
        live.disconnect()
        freed_after_cleanup: list[bool] = []
        async with asyncio.timeout(10):
            while True:
                if await slot_counters(app, client, ip) == (0, 0):
                    freed_after_cleanup.append(provider.cleaned == 1)
                    break
                assert provider.active <= 1
                await asyncio.sleep(0.02)
        await live.wait()
    assert freed_after_cleanup == [True]  # never freed while the turn was still settling


async def test_rapid_disconnect_and_reconnect_never_runs_more_turns_than_the_cap(
    database_settings: Settings, catalog: None
) -> None:
    ip, provider = random_ip(), SlowCancelMock(cleanup=0.6)
    async with stream_app(
        database_settings,
        provider=provider,
        ai_stream_max_per_session=2,
        ai_stream_max_per_ip=4,
        rate_limit_assistant_per_session_per_hour=1000,
    ) as (app, client, _):
        contexts, lives = [], []
        for _ in range(14):  # connect, leave at once, connect again
            context = live_stream(app, client, QUERY, ip)
            live = await context.__aenter__()
            before = provider.entered
            async with asyncio.timeout(10):  # admitted and in its provider call, or refused
                while provider.entered == before and not any(  # noqa: ASYNC110 - polls another task's state
                    m.get("status") == 429 for m in live.messages
                ):
                    await asyncio.sleep(0.005)
            live.disconnect()
            contexts.append(context)
            lives.append(live)
        await asyncio.gather(*(live.wait() for live in lives))
        for context in contexts:
            await context.__aexit__(None, None, None)
        refused = sum(1 for live in lives if live.status == 429)
        assert await slot_counters(app, client, ip) == (0, 0)
    assert provider.max_active <= 2  # the session cap, whatever the reconnect timing
    assert refused >= 1  # and the cap did engage
    assert provider.entered <= len(lives) - refused  # a stream may leave before its call
