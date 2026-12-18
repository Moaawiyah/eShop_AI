"""Per-process bounds on keyword searches while Redis is down (SHOP-082)."""

from __future__ import annotations

import asyncio

import pytest

from app.modules.ai.degraded import DegradedGuard
from app.modules.ai.errors import AssistantBusyError

pytestmark = pytest.mark.anyio


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_at_most_k_searches_run_at_once_and_the_excess_is_refused_at_once() -> None:
    guard = DegradedGuard(3, 1000, 1000, per_client_per_minute=1000)
    release = asyncio.Event()
    running = peak = 0

    async def search() -> str:
        nonlocal running, peak
        try:
            async with guard.search():
                running += 1
                peak = max(peak, running)
                await release.wait()
                running -= 1
                return "ok"
        except AssistantBusyError:
            return "busy"

    tasks = [asyncio.create_task(search()) for _ in range(20)]
    await asyncio.sleep(0.05)  # every task has run up to its first wait
    assert peak == 3
    assert sum(t.done() and t.result() == "busy" for t in tasks) == 17  # refused, not queued
    release.set()
    results = await asyncio.gather(*tasks)
    assert results.count("ok") == 3
    assert results.count("busy") == 17


async def test_the_slot_is_released_when_the_search_fails_or_is_cancelled() -> None:
    guard = DegradedGuard(1, 1000, 1000, per_client_per_minute=1000)
    with pytest.raises(RuntimeError):
        async with guard.search():
            raise RuntimeError("catalog down")
    async with guard.search():  # the slot came back
        pass

    started = asyncio.Event()

    async def hold() -> None:
        async with guard.search():
            started.set()
            await asyncio.sleep(10)

    task = asyncio.create_task(hold())
    await started.wait()
    with pytest.raises(AssistantBusyError):
        async with guard.search():
            pass
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with guard.search():
        pass


async def test_the_token_bucket_bounds_throughput_and_refills_with_time() -> None:
    clock = Clock()
    guard = DegradedGuard(50, 2, 3, clock, per_client_per_minute=1000)  # 2 per second, burst of 3
    for _ in range(3):
        async with guard.search():
            pass
    with pytest.raises(AssistantBusyError):
        async with guard.search():
            pass
    clock.now += 0.5  # one token back
    async with guard.search():
        pass
    with pytest.raises(AssistantBusyError):
        async with guard.search():
            pass
    clock.now += 100  # the bucket never exceeds its burst
    for _ in range(3):
        async with guard.search():
            pass
    with pytest.raises(AssistantBusyError):
        async with guard.search():
            pass


async def test_a_refusal_is_an_http_503_with_retry_after() -> None:
    error = AssistantBusyError()
    assert (error.status_code, error.code, error.headers) == (
        503,
        "assistant_busy",
        {"Retry-After": "2"},
    )
