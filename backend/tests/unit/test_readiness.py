"""Readiness lifecycle and dependency checks."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.core.readiness import Readiness


def test_starts_not_ready_and_toggles() -> None:
    readiness = Readiness()
    assert readiness.is_ready is False
    readiness.mark_ready()
    assert readiness.is_ready is True
    readiness.mark_not_ready()
    assert readiness.is_ready is False


@pytest.mark.anyio
async def test_evaluate_requires_lifecycle_and_every_check() -> None:
    results = {"database": True, "cache": True}
    calls: list[str] = []

    def check(name: str):  # type: ignore[no-untyped-def]
        async def run() -> bool:
            calls.append(name)
            return results[name]

        return run

    readiness = Readiness()
    readiness.register_check("database", check("database"))
    readiness.register_check("cache", check("cache"))
    assert readiness.check_names == ["cache", "database"]
    assert await readiness.evaluate() is False  # not started: checks are not run
    assert calls == []
    readiness.mark_ready()
    assert await readiness.evaluate() is True
    results["database"] = False
    assert await readiness.evaluate() is False


@pytest.mark.anyio
async def test_evaluate_without_checks_follows_the_lifecycle() -> None:
    readiness = Readiness()
    readiness.mark_ready()
    assert await readiness.evaluate() is True


@pytest.mark.anyio
async def test_non_critical_checks_run_but_do_not_gate_readiness() -> None:
    calls: list[str] = []

    async def failing() -> bool:
        calls.append("redis")
        return False

    async def healthy() -> bool:
        calls.append("database")
        return True

    readiness = Readiness()
    readiness.register_check("database", healthy)
    readiness.register_check("redis", failing, critical=False)
    readiness.mark_ready()
    assert readiness.critical_check_names == ["database"]
    assert await readiness.evaluate() is True
    assert calls == ["database", "redis"]


@pytest.mark.anyio
async def test_a_failing_critical_check_fails_even_when_others_pass() -> None:
    async def failing() -> bool:
        return False

    async def healthy() -> bool:
        return True

    readiness = Readiness()
    readiness.register_check("database", failing)
    readiness.register_check("redis", healthy, critical=False)
    readiness.mark_ready()
    assert await readiness.evaluate() is False


@pytest.mark.anyio
async def test_checks_run_side_by_side_within_one_limit() -> None:
    async def slow() -> bool:
        await asyncio.sleep(0.1)
        return True

    readiness = Readiness()
    for name in ("a", "b", "c", "d"):
        readiness.register_check(name, slow)
    readiness.mark_ready()
    started = time.monotonic()
    assert await readiness.evaluate() is True
    assert time.monotonic() - started < 0.35  # one after the other: 0.4 s


@pytest.mark.anyio
async def test_a_check_that_ignores_cancellation_cannot_hold_the_answer() -> None:
    release = asyncio.Event()
    calls = 0

    async def stuck() -> bool:
        nonlocal calls
        calls += 1
        await release.wait()
        return True

    readiness = Readiness(limit_seconds=0.05)
    readiness.register_check("database", stuck)
    readiness.mark_ready()
    assert await readiness.evaluate() is False
    assert await readiness.evaluate() is False
    assert calls == 1  # the running check is joined, not started again
    release.set()
    assert await readiness.evaluate() is True


@pytest.mark.anyio
async def test_a_check_that_raises_counts_as_failed() -> None:
    async def broken() -> bool:
        raise RuntimeError("unexpected")

    readiness = Readiness()
    readiness.register_check("database", broken)
    readiness.mark_ready()
    assert await readiness.evaluate() is False
