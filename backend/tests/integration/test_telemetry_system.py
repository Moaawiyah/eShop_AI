"""The real API and worker with metrics and traces on: numbers, privacy, outages (SHOP-088)."""

from __future__ import annotations

import asyncio
import urllib.request
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.core.telemetry import metrics, tracing
from app.database.engine import Database
from app.modules.cart.maintenance import JOB_GUEST_CART_CLEANUP
from app.platform.jobs import JobQueue, ScheduleSpec, job_signals, job_stats
from app.worker import run_worker
from tests.integration.assistant_support import ask, assistant_settings
from tests.integration.auth_support import CsrfClient, register, running_app, sign_in
from tests.integration.commerce_support import ADDRESS, paid_order, seed_products
from tests.redis_fault_proxy import fault_proxy
from tests.telemetry_support import KeptSpans, parse, series

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]
CANARY = "zebrafish"
EMAIL = f"{CANARY}@example.com"


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[KeptSpans]:
    kept = KeptSpans()
    monkeypatch.setattr("app.bootstrap_telemetry.build_tracer", lambda *_: kept.tracer)
    yield kept
    kept.tracer.close()
    metrics.use(None)
    tracing.use(None)


def observed(settings: Settings, **values: Any) -> Settings:
    on = {"metrics_enabled": True, "tracing_enabled": True, "metrics_sample_interval_seconds": 1}
    return assistant_settings(settings, **on, **values)


@asynccontextmanager
async def observed_app(settings: Settings, port: int) -> AsyncIterator[tuple[FastAPI, CsrfClient]]:
    async with running_app(observed(settings, metrics_port=port)) as (app, client):
        app.state.readiness.mark_ready()
        app.state.telemetry.start()
        try:
            yield app, client
        finally:
            await app.state.telemetry.stop_sampling()
            await app.state.telemetry.close()


async def scrape(port: int) -> str:
    def get() -> str:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5) as answer:
            return str(answer.read().decode())

    return await asyncio.to_thread(get)


async def test_a_shopping_trip_leaves_numbers_but_no_customer_data(
    clean_tables: Engine, database_settings: Settings, kept: KeptSpans, free_port: int
) -> None:
    direct = Database(database_settings)
    async with direct.session() as session:
        seed = await seed_products(session)
    await direct.dispose()
    async with observed_app(database_settings, free_port) as (_, client):
        assert (await register(client, EMAIL)).status_code == 202
        assert (await sign_in(client, EMAIL, "wrong password " + CANARY)).status_code == 401
        assert (await sign_in(client, EMAIL)).status_code == 200
        await client.get("/api/v1/products", params={"q": CANARY})
        address = {**ADDRESS, "line1": f"4 {CANARY} Street"}
        await paid_order(client, seed.cheap, shipping_address=address)
        assert (await ask(client, f"a laptop for {CANARY}")).status_code == 200
        await asyncio.sleep(1.2)
        exposition = await scrape(free_port)
    parsed = parse(exposition)
    dump = kept.dump()
    for output in (exposition, dump):
        assert CANARY not in output.lower()
        assert "SELECT " not in output
        assert str(ADDRESS["postal_code"]) not in exposition
    assert series(parsed, "eshop_checkouts_total", outcome="paid") == 1
    assert series(parsed, "eshop_payments_total", outcome="approved") == 1
    assert series(parsed, "eshop_assistant_turn_duration_seconds_count") == 1
    assert series(parsed, "eshop_dependency_up", dependency="database") == 1
    assert series(parsed, "eshop_dependency_up", dependency="redis") == 1
    assert not any(name.startswith("eshop_jobs_") for name, _ in parsed)  # the Watchdog's
    names = {span.name for span in kept.finished()}
    assert {"POST /api/v1/orders", "postgresql SELECT", "redis EVALSHA"} <= names
    assert any(name == "assistant step" for name in names)
    assert any(name == "llm generate" for name in names)


async def test_a_replayed_checkout_is_not_a_second_payment(
    clean_tables: Engine, database_settings: Settings, kept: KeptSpans, free_port: int
) -> None:
    from tests.integration.commerce_support import STANDARD_SHIPPING, add_to_cart, order_body, place

    direct = Database(database_settings)
    async with direct.session() as session:
        seed = await seed_products(session)
    await direct.dispose()
    async with observed_app(database_settings, free_port) as (_, client):
        await register(client)
        await sign_in(client)
        body = order_body(1000 + STANDARD_SHIPPING)
        assert (await place(client, body)).status_code in (409, 422)  # nothing in the cart
        await add_to_cart(client, seed.cheap, 1)
        for _ in range(2):
            assert (await place(client, body, key="telemetry-replay-1")).status_code in (200, 201)
        parsed = parse(await scrape(free_port))
    assert series(parsed, "eshop_checkouts_total", outcome="paid") == 1
    assert series(parsed, "eshop_checkouts_total", outcome="replayed") == 1
    assert series(parsed, "eshop_checkouts_total", outcome="cart_empty") == 1
    assert series(parsed, "eshop_payments_total", outcome="approved") == 1


async def test_metrics_answer_while_the_database_is_silent(
    migrated: Engine, database_settings: Settings, kept: KeptSpans, free_port: int
) -> None:
    async with fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as p:
        behind = database_settings.model_copy(
            update={"postgres_host": "127.0.0.1", "postgres_port": p.port}
        )
        async with observed_app(behind, free_port) as (_, client):
            await asyncio.sleep(0.5)
            before = parse(await scrape(free_port))
            assert series(before, "eshop_dependency_up", dependency="database") == 1
            p.hung = True
            await asyncio.sleep(4)  # one interval and the limit of a source
            async with asyncio.timeout(1):
                parsed = parse(await scrape(free_port))
            assert series(parsed, "eshop_sample_ok", source="dependencies") == 1
            assert series(parsed, "eshop_dependency_up", dependency="database") == 0
            assert series(parsed, "eshop_dependency_up", dependency="redis") == 1
            assert (await client.get("/health/live")).status_code == 200


async def test_the_worker_continues_the_trace_and_counts_its_job(
    clean_tables: Engine,
    database_settings: Settings,
    kept: KeptSpans,
    free_port: int,
    tmp_path: Any,
) -> None:
    settings = observed(
        database_settings,
        worker_metrics_port=free_port,
        worker_heartbeat_file=str(tmp_path / "beat"),
        job_poll_interval_seconds=0.05,
        shutdown_timeout_seconds=5,
    )
    stop = asyncio.Event()
    task = asyncio.create_task(run_worker(settings, stop))
    database = Database(database_settings)
    try:
        await asyncio.sleep(1)
        with tracing.root("POST /x") as request:
            request.set(method="POST")
            expected = tracing.trace_id()
            async with database.session() as session:
                await JobQueue().enqueue(session, JOB_GUEST_CART_CLEANUP, {})
                await session.commit()
        labels = {"job_type": JOB_GUEST_CART_CLEANUP, "outcome": "succeeded"}
        async with asyncio.timeout(15):
            done = 0.0
            while done < 2:  # this one and the one of the schedule
                await asyncio.sleep(0.2)
                parsed = parse(await scrape(free_port))
                done = series(parsed, "eshop_jobs_finished_total", **labels) or 0
        assert series(parsed, "eshop_db_pool_connections", state="idle") is not None
        assert series(parsed, "eshop_jobs_dead_letters") is None  # the Watchdog's
        traces = {format(s.context.trace_id, "032x") for s in kept.named("job ")}
        assert expected in traces
    finally:
        stop.set()
        await asyncio.wait_for(task, 15)
        await database.dispose()


async def test_the_state_of_the_job_system(
    clean_tables: Engine, database_settings: Settings
) -> None:
    now = datetime.now(UTC)
    insert = (
        "INSERT INTO jobs (job_type, payload, status, run_at, max_attempts, attempts,"
        " dead_lettered_at, discarded_at) VALUES ('demo', '{}', :s, :r, 3, 0, :d, :x)"
    )
    rows = [
        ("queued", now - timedelta(minutes=1), None, None),
        ("queued", now + timedelta(minutes=5), None, None),
        ("failed", now, now, None),
        ("failed", now, now, now),
    ]
    with clean_tables.begin() as connection:
        for status, run_at, dead, discarded in rows:
            connection.execute(text(insert), {"s": status, "r": run_at, "d": dead, "x": discarded})
    schedules = [
        ScheduleSpec("fired", "demo", 3600, enabled=True),
        ScheduleSpec("missed", "demo", 3600, enabled=True),
        ScheduleSpec("disabled", "demo", 3600),
    ]
    with clean_tables.begin() as connection:
        connection.execute(
            text("INSERT INTO job_schedule_slots (schedule_name, slot_start) VALUES ('fired', :s)"),
            {"s": now},
        )
    beats = [("healthy", "idle", 5), ("hung", "busy", 300), ("gone", "stopped", 5)]
    with clean_tables.begin() as connection:
        for worker, state, age in beats:
            connection.execute(
                text("INSERT INTO worker_heartbeats VALUES (:w, :start, :at, :s, :at)"),
                {
                    "w": worker,
                    "s": state,
                    "start": now - timedelta(hours=1),  # side by side, none replaced another
                    "at": now - timedelta(seconds=age),
                },
            )
    database = Database(database_settings)
    async with database.session() as session:
        stats = await job_stats(session, schedules, now)
        signals = await job_signals(session, now, timedelta(seconds=90))
    await database.dispose()
    assert (stats.due, stats.scheduled, stats.running, stats.dead_letters) == (1, 1, 0, 1)
    assert stats.overdue == {"fired": False, "missed": True}
    assert signals.last_beat_at == now - timedelta(seconds=5)
    # The age of the newest beat hides the hung worker.
    assert (signals.fresh_workers, signals.stale_workers) == (1, 1)
