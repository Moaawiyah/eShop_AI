"""Worker health rule and the scheduler heartbeat (SHOP-075/076)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.platform.jobs import LoopTurns
from app.worker import heartbeat_writer, schedule_loop
from app.worker_health import alive, healthy, live_heartbeat_path, main, scheduler_heartbeat_path

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_health_needs_both_heartbeats_to_be_fresh(tmp_path: Path) -> None:
    claim = tmp_path / "beat"
    scheduler = scheduler_heartbeat_path(claim)
    assert not healthy(claim, 30)
    claim.touch()
    assert not healthy(claim, 30)  # the scheduler never reported
    scheduler.touch()
    assert healthy(claim, 30)
    os.utime(scheduler, (1, 1))
    assert not healthy(claim, 30)  # a dead scheduler makes the worker unhealthy
    scheduler.touch()
    os.utime(claim, (1, 1))
    assert not healthy(claim, 30)  # a stalled job loop does too


def test_the_container_check_and_the_cli_share_one_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    claim = tmp_path / "beat"
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(claim))
    monkeypatch.setenv("WORKER_HEALTH_MAX_AGE_SECONDS", "30")
    assert main([]) == 1
    claim.touch()
    scheduler_heartbeat_path(claim).touch()
    assert main([]) == 0
    monkeypatch.setenv("WORKER_HEALTH_MAX_AGE_SECONDS", "not-a-number")
    assert main([]) == 1


def test_the_live_option_reads_only_the_live_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    claim = tmp_path / "beat"
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(claim))
    claim.touch()
    scheduler_heartbeat_path(claim).touch()
    assert main([]) == 0
    assert main(["--live"]) == 1  # the worker never reported
    live_heartbeat_path(claim).touch()
    os.utime(claim, (1, 1))
    os.utime(scheduler_heartbeat_path(claim), (1, 1))
    assert (main(["--live"]), main([])) == (0, 1)  # an outage: alive, but not healthy
    assert not alive(claim, -1)
    assert main(["--lvie"]) == 2  # a typing error must not pass as the other check


def test_the_container_check_runs_without_the_application(tmp_path: Path) -> None:
    claim = tmp_path / "beat"
    claim.touch()
    scheduler_heartbeat_path(claim).touch()
    env = {"PATH": os.environ["PATH"], "WORKER_HEARTBEAT_FILE": str(claim)}
    command = [sys.executable, "-X", "importtime", "-m", "app.worker_health"]
    result = subprocess.run(  # noqa: S603  (fixed command, no untrusted input)
        command, cwd=BACKEND_DIR, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0
    imported = result.stderr
    assert "pydantic" not in imported
    assert "sqlalchemy" not in imported


class _Scheduler:
    def __init__(self, outcomes: list[bool]) -> None:
        self.outcomes = outcomes
        self.calls = 0
        self.stop_after: tuple[int, asyncio.Event] | None = None

    async def tick(self) -> None:
        self.calls += 1
        if self.stop_after and self.calls >= self.stop_after[0]:
            self.stop_after[1].set()  # the loop ends after this tick (its beat still runs)
        if not self.outcomes[min(self.calls, len(self.outcomes)) - 1]:
            raise RuntimeError("tick failed")


async def _run(scheduler: _Scheduler, beats: list[int], ticks: int) -> None:
    stop = asyncio.Event()
    scheduler.stop_after = (ticks, stop)

    def on_tick() -> None:
        beats.append(scheduler.calls)

    await schedule_loop(scheduler, stop, 0.01, on_tick=on_tick)  # type: ignore[arg-type]


def test_the_scheduler_beats_after_each_successful_tick_only() -> None:
    beats: list[int] = []
    asyncio.run(_run(_Scheduler([True, False, True]), beats, 3))
    assert beats[0] == 1
    assert 2 not in beats  # the failed tick did not report health
    assert 3 in beats


def test_a_scheduler_that_never_ticks_leaves_the_worker_unhealthy(tmp_path: Path) -> None:
    claim = tmp_path / "beat"
    heartbeat_writer(claim)()  # the job loop is fine ...
    assert not healthy(claim, 30)  # ... but the scheduler never wrote its heartbeat


def test_the_live_file_is_as_old_as_the_slowest_loop() -> None:
    now = 100.0
    reported: list[float] = []
    turns = LoopTurns(reported.append, ("jobs", "schedules"), clock=lambda: now)
    turns.turn("jobs")
    now = 200.0
    turns.turn("jobs")
    assert reported == [100.0, 100.0]  # the other loop is stuck since the start
    turns.turn("schedules")
    assert reported[-1] == 200.0


def test_a_failed_tick_still_counts_as_a_turn() -> None:
    turns: list[int] = []
    scheduler = _Scheduler([False])
    stop = asyncio.Event()
    scheduler.stop_after = (2, stop)
    asyncio.run(
        schedule_loop(scheduler, stop, 0.01, on_turn=lambda: turns.append(1))  # type: ignore[arg-type]
    )
    assert len(turns) == 2
