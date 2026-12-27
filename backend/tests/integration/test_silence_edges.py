"""Three edges of the rules in `app/database/silence.py` and the job runner (review of PR #194).

Each test failed when the line it protects was removed: the check for connections opened before
a silence, the limit on recording a success, and the difference between a lost answer and a no.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import JobContext
from tests.integration.commerce_support import customer_client, seed_products
from tests.integration.jobs_support import Harness
from tests.redis_fault_proxy import fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]
LEASE_SECONDS = 2.0


def behind(settings: Settings, port: int) -> Settings:
    return settings.model_copy(update={"postgres_host": "127.0.0.1", "postgres_port": port})


async def test_one_lost_answer_makes_every_idle_connection_a_suspect(
    database_settings: Settings, migrated: Engine
) -> None:
    """The worker's case: no answer limit, several idle connections, all of them dead."""
    async with fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as p:
        database = Database(behind(database_settings, p.port))

        async def ask() -> object:
            async with asyncio.timeout(1), database.session() as session:
                return await session.scalar(text("SELECT 1"))

        try:
            together = asyncio.Barrier(4)

            async def warm() -> None:
                async with database.session() as session:
                    await session.execute(text("SELECT 1"))
                    await together.wait()

            await asyncio.gather(*(warm() for _ in range(4)))
            assert database.engine.pool.checkedin() == 4  # type: ignore[attr-defined]
            p.strand_open()
            with pytest.raises(TimeoutError):
                await ask()
            assert await ask() == 1  # not once more for each of the other three
        finally:
            await database.dispose()


async def test_packets_lost_when_the_job_ends_do_not_stop_the_worker(
    clean_tables: Engine, database_settings: Settings
) -> None:
    async with fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as p:
        database = Database(behind(database_settings, p.port))
        harness = Harness(database, lambda: datetime.now(UTC))  # type: ignore[arg-type]
        runs = 0

        async def handler(_: JobContext) -> None:
            nonlocal runs
            runs += 1
            if runs == 1:
                p.strand_open()

        harness.handle("demo", handler)
        job_id = await harness.enqueue()
        stop = asyncio.Event()
        running = asyncio.create_task(harness.worker(lease_seconds=LEASE_SECONDS).run(stop))
        try:
            started = time.monotonic()
            direct = Database(database_settings)
            watcher = Harness(direct, lambda: datetime.now(UTC))  # type: ignore[arg-type]
            async with asyncio.timeout(20):
                while True:
                    if (await watcher.detail(job_id)).job.status == "succeeded":
                        break
                    await asyncio.sleep(0.1)
            assert time.monotonic() - started < 15
            assert runs == 2  # the first result was lost, so the lease expired
            await direct.dispose()
        finally:
            stop.set()
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running
            await database.dispose()


SLOW_COMMIT = """
CREATE FUNCTION slow_commit() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN PERFORM pg_sleep(4); RETURN NULL; END $$;
CREATE CONSTRAINT TRIGGER slow_commit AFTER INSERT ON cart_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION slow_commit();
"""
KILL = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"


async def test_a_commit_the_server_refused_is_not_reported_as_perhaps_saved(
    clean_tables: Engine, database_settings: Settings
) -> None:
    """The backend is ended while a deferred trigger runs: it says so, and nothing was saved."""
    direct = Database(database_settings)
    try:
        async with direct.session() as session:
            seed = await seed_products(session)
        with clean_tables.begin() as connection:
            connection.execute(text(SLOW_COMMIT))
        async with customer_client(database_settings) as (_, client):
            item = f"/api/v1/cart/items/{seed.cheap}"
            saving = asyncio.create_task(client.put(item, json={"quantity": 1}))
            async with asyncio.timeout(4), direct.session() as session:
                while True:
                    if (await session.execute(text(KILL))).all():
                        break
                    await asyncio.sleep(0.05)
            response = await saving
        assert response.status_code == 503, response.text
        assert "may have been saved" not in response.text
        with clean_tables.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM cart_items")).scalar_one() == 0
    finally:
        with clean_tables.begin() as connection:
            connection.execute(text("DROP TRIGGER IF EXISTS slow_commit ON cart_items"))
            connection.execute(text("DROP FUNCTION IF EXISTS slow_commit"))
        await direct.dispose()
