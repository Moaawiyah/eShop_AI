"""The numbers the Watchdog judges by, from real rows and counters (SHOP-090).

The application's role can write what is read here and a clock can be wrong, so a time that has not
come yet must never look like a sign of life.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.core.telemetry.catalog import REQUESTS_DAY, SPEND_DAY, SPEND_MONTH, TOKENS_DAY
from app.database.engine import Database
from app.database.redis import RedisStore
from app.platform.gatekeeper import (
    GatekeeperConfig,
    PolicyRegistry,
    TokenLimits,
    TokenPrices,
    budget_readings,
)
from app.platform.gatekeeper.budget import TokenScope
from app.platform.gatekeeper.fallback import FallbackKind
from app.platform.gatekeeper.quota import request_day_key, spend_day_key, spend_month_key
from app.platform.jobs import JobSignals, JobStats, ScheduleSpec, job_signals, job_stats
from app.platform.jobs.signals import RECENT_JOBS
from tests.integration.gatekeeper_support import (
    START,
    Clock,
    make_gatekeeper,
    make_policy,
    unique_provider,
)

pytestmark = pytest.mark.anyio
SILENT = timedelta(seconds=90)
YEAR = timedelta(days=365)
SCHEDULES = [ScheduleSpec("cleanup", "demo", 3600, enabled=True)]


async def read(settings: Settings, now: datetime) -> tuple[JobStats, JobSignals]:
    database = Database(settings)
    try:
        async with database.session() as session:
            return await job_stats(session, SCHEDULES, now), await job_signals(session, now, SILENT)
    finally:
        await database.dispose()


def add_jobs(engine: Engine, count: int = 1, **values: Any) -> None:
    row = {"status": "succeeded", "started": None, "finished": None, "lease": None} | values
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (job_type, payload, status, run_at, max_attempts, attempts,"
                " started_at, finished_at, locked_until)"
                " SELECT 'demo', '{}', :status, now(), 3, 1, :started, :finished, :lease"
                " FROM generate_series(1, :count)"
            ),
            row | {"count": count},
        )


def add_worker(engine: Engine, name: str, started: datetime, beat: datetime) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO worker_heartbeats VALUES (:n, :s, :b, 'idle', :b)"),
            {"n": name, "s": started, "b": beat},
        )


async def test_movement_is_looked_for_in_the_newest_jobs(
    clean_tables: Engine, database_settings: Settings
) -> None:
    now = datetime.now(UTC)
    old, recent = now - timedelta(hours=5), now - timedelta(seconds=20)
    add_jobs(clean_tables, RECENT_JOBS, started=old, finished=old)
    add_jobs(clean_tables, started=old, finished=recent)
    _, signals = await read(database_settings, now)
    assert signals.last_activity_at == recent


async def test_starts_and_ends_that_have_not_come_yet_are_no_movement(
    clean_tables: Engine, database_settings: Settings
) -> None:
    now = datetime.now(UTC)
    add_jobs(clean_tables, started=now + YEAR, finished=now + YEAR)
    _, signals = await read(database_settings, now)
    assert signals.last_activity_at is None


@pytest.mark.parametrize(
    ("lease", "counted"),
    [
        (timedelta(seconds=30), 1),
        (timedelta(minutes=60), 1),  # the longest that can be set
        (timedelta(seconds=-1), 0),  # its worker is gone
        (timedelta(hours=2), 0),  # no worker renews for that long
        (YEAR, 0),
    ],
)
async def test_only_a_plausible_lease_is_movement(
    clean_tables: Engine, database_settings: Settings, lease: timedelta, counted: int
) -> None:
    now = datetime.now(UTC)
    add_jobs(clean_tables, status="running", started=now - timedelta(hours=1), lease=now + lease)
    _, signals = await read(database_settings, now)
    assert signals.leased == counted


async def test_a_worker_from_the_future_is_silent_and_hides_no_other(
    clean_tables: Engine, database_settings: Settings
) -> None:
    now = datetime.now(UTC)
    started, beat = now - timedelta(hours=1), now - timedelta(minutes=10)
    add_worker(clean_tables, "hung", started, beat)
    add_worker(clean_tables, "forged", now + YEAR, now + YEAR)
    _, signals = await read(database_settings, now)
    assert signals.last_beat_at == beat
    assert signals.newest_start_at == started
    assert (signals.fresh_workers, signals.stale_workers) == (0, 2)


async def test_a_slot_from_the_future_does_not_hide_a_late_schedule(
    clean_tables: Engine, database_settings: Settings
) -> None:
    now = datetime.now(UTC)
    slot = text("INSERT INTO job_schedule_slots (schedule_name, slot_start) VALUES ('cleanup', :t)")
    with clean_tables.begin() as connection:
        connection.execute(slot, {"t": now + YEAR})
    assert (await read(database_settings, now))[0].overdue == {"cleanup": True}
    with clean_tables.begin() as connection:
        connection.execute(slot, {"t": now})
    assert (await read(database_settings, now))[0].overdue == {"cleanup": False}


@pytest.mark.usefixtures("live_redis")
async def test_each_budget_is_read_from_its_own_counter(database_settings: Settings) -> None:
    model, shop = unique_provider(), unique_provider()
    policy = make_policy(requests_per_day=50, budget_cents_per_day=60, budget_cents_per_month=700)
    config = GatekeeperConfig(
        registry=PolicyRegistry({shop: policy}),
        external_sources_enabled=True,
        external_llm_enabled=False,
        prices=TokenPrices(1, 1),
        slot_ttl_seconds=60,
        tokens=TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE, 1000, 100_000),
    )
    redis = RedisStore(database_settings)
    try:
        await make_gatekeeper(redis, {}).record_tokens(TokenScope(model), 42)
        for key, value in (
            (request_day_key(shop, START), 5),
            (spend_day_key(shop, START), 6),
            (spend_month_key(shop, START), 77),
        ):
            await redis.client.set(key, value, ex=60)
        found = await budget_readings(redis, config, model, Clock())
    finally:
        await redis.close()
    used = {(item.provider, item.budget): (item.used, item.limit) for item in found}
    assert used[(model, TOKENS_DAY)] == (42, 1000)
    assert used[(shop, REQUESTS_DAY)] == (5, 50)
    assert used[(shop, SPEND_DAY)] == (6, 60)
    assert used[(shop, SPEND_MONTH)] == (77, 700)
