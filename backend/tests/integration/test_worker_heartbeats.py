"""The table `worker_heartbeats`: schema, writing, pruning and database faults (ADR-0027)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import HeartbeatReporter, WorkerPulse, WorkerState
from tests.integration.conftest import run_alembic
from tests.integration.jobs_support import FakeClock

pytestmark = pytest.mark.anyio
TABLE = "worker_heartbeats"


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


def rows(engine: Engine) -> dict[str, Any]:
    with engine.connect() as conn:
        found = conn.execute(text(f"SELECT * FROM {TABLE}")).all()  # noqa: S608 - fixed name
    return {row.worker_id: row for row in found}


async def test_one_row_follows_the_pulse(database: Database, clean_tables: Engine) -> None:
    clock = FakeClock()
    pulse = WorkerPulse(clock=clock)
    reporter = HeartbeatReporter(database.sessions, "w1", pulse)
    started = clock.now
    await reporter.write()
    clock.advance(seconds=5)
    pulse.enter(WorkerState.BUSY)
    clock.advance(seconds=5)
    pulse.beat()
    await reporter.write()
    row = rows(clean_tables)["w1"]
    assert (row.state, row.started_at) == ("busy", started)
    assert (row.state_since, row.last_beat_at) == (
        started + timedelta(seconds=5),
        started + timedelta(seconds=10),
    )
    clock.advance(seconds=60)  # the job loop hangs: reporting must not hide it
    await reporter.write()
    assert rows(clean_tables)["w1"].last_beat_at == started + timedelta(seconds=10)


async def test_workers_gone_for_a_week_are_forgotten(
    database: Database, clean_tables: Engine
) -> None:
    clock = FakeClock()
    for name, days in (("old", 8), ("recent", 6), ("new", 0)):
        reporter = HeartbeatReporter(database.sessions, name, WorkerPulse(clock=clock))
        await reporter.write()
        await reporter.prune()
        clock.advance(days=days)
    assert set(rows(clean_tables)) == {"recent", "new"}


async def test_a_missing_table_or_an_outage_never_ends_the_reporting(
    database: Database, clean_tables: Engine
) -> None:
    """Also the case of a new worker on the schema of the previous release."""
    pulse = WorkerPulse()
    reporter = HeartbeatReporter(database.sessions, "w1", pulse, interval_seconds=0.05)
    run_alembic(clean_tables, "downgrade", "0025")
    task = asyncio.create_task(reporter.run())
    try:
        await asyncio.sleep(0.3)
        assert not task.done()
        run_alembic(clean_tables, "upgrade", "head")
        async with asyncio.timeout(10):
            stored = rows(clean_tables)
            while "w1" not in stored:
                await asyncio.sleep(0.05)
                stored = rows(clean_tables)
    finally:
        run_alembic(clean_tables, "upgrade", "head")
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def test_schema_has_only_the_documented_columns_and_known_states(clean_tables: Engine) -> None:
    columns = {column["name"] for column in inspect(clean_tables).get_columns(TABLE)}
    assert columns == {"worker_id", "started_at", "last_beat_at", "state", "state_since"}
    with pytest.raises(IntegrityError), clean_tables.begin() as conn:
        conn.execute(text(f"INSERT INTO {TABLE} VALUES ('w', now(), now(), 'lost', now())"))  # noqa: S608
