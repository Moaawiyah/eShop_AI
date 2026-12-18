"""Slot alignment for single-run schedules and the worker health signal."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.platform.jobs import ScheduleSpec
from app.platform.jobs.schedule import slot_starts
from app.worker import heartbeat_writer
from app.worker_health import fresh

HOURLY = ScheduleSpec("hourly", "x", 3600, enabled=True)


def test_slots_are_aligned_to_the_interval_so_every_instance_agrees() -> None:
    now = datetime(2026, 12, 16, 10, 42, 17, tzinfo=UTC)
    assert slot_starts(HOURLY, now, timedelta(0)) == [datetime(2026, 12, 16, 10, tzinfo=UTC)]


def test_missed_slots_are_replayed_only_inside_the_window() -> None:
    now = datetime(2026, 12, 16, 10, 5, tzinfo=UTC)
    narrow = slot_starts(HOURLY, now, timedelta(minutes=10))
    assert narrow == [datetime(2026, 12, 16, 10, tzinfo=UTC)]
    wide = slot_starts(HOURLY, now, timedelta(hours=3))
    assert [slot.hour for slot in wide] == [8, 9, 10]  # 07:00 started before now - 3 h


def test_health_signal_follows_the_heartbeat_age(tmp_path: Path) -> None:
    beat_file = tmp_path / "beat"
    assert not fresh(beat_file, 30)  # no heartbeat yet
    heartbeat_writer(beat_file)()
    assert fresh(beat_file, 30)
    os.utime(beat_file, (1, 1))
    assert not fresh(beat_file, 30)  # stale
