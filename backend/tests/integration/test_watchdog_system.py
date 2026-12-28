"""The real Watchdog process against real services that stop, go silent or get slow (SHOP-090)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.platform.gatekeeper.quota import request_day_key
from app.platform.jobs import JobQueue
from tests.integration.commerce_support import ADDRESS
from tests.log_leak_capture import capture_process_output
from tests.redis_fault_proxy import FaultProxy, fault_proxy
from tests.telemetry_support import parse, series

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.loopback,
    pytest.mark.usefixtures("live_redis", "watchdog_accounts"),
]
BACKEND = Path(__file__).resolve().parents[2]
INTERVAL, LIMIT = 0.8, 0.7  # short, but with room for a busy machine
CANARY = "zebrafish"


class FakeApi:
    """Answers `/ready` like the API: ready, not ready, slow; or not at all (the proxy)."""

    status, delay = "200 OK", 0.0
    paths: set[str]

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
            request = (await reader.readuntil(b"\r\n\r\n")).decode()
            self.paths.add(request.split()[1])
            await asyncio.sleep(self.delay)
            writer.write(f"HTTP/1.1 {self.status}\r\nContent-Length: 0\r\n\r\n".encode())
            await writer.drain()
        writer.close()


class Watched:
    def __init__(self, port: int, process: asyncio.subprocess.Process, log: Path) -> None:
        self.port, self.process, self.log = port, process, log
        self.database: FaultProxy
        self.redis: FaultProxy
        self.api: FaultProxy
        self.fake_api: FakeApi

    async def get(self, path: str) -> tuple[int, str]:
        def fetch() -> tuple[int, str]:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=2) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode()

        return await asyncio.to_thread(fetch)

    async def states(self) -> dict[str, str]:
        document = json.loads((await self.get("/status"))[1])
        return {name: item["state"] for name, item in document["components"].items()}

    async def metrics(self) -> dict[Any, float]:
        return parse((await self.get("/metrics"))[1])

    async def until(self, check: Callable[[], Awaitable[bool]], seconds: float = 20) -> None:
        async with asyncio.timeout(seconds):
            while not await check():  # noqa: ASYNC110 - another process
                await asyncio.sleep(0.05)

    async def becomes(self, **expected: str) -> dict[str, str]:
        async def reached() -> bool:
            return expected.items() <= (await self.states()).items()

        try:
            await self.until(reached)
        except TimeoutError:
            pytest.fail(f"expected {expected}, found {await self.states()}\n{self.log.read_text()}")
        return await self.states()

    async def heartbeat(self) -> float:
        name = "eshop_watchdog_last_round_timestamp_seconds"
        return series(await self.metrics(), name) or 0.0

    def changes(self) -> list[dict[str, Any]]:
        lines = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [line for line in lines if line["event"] == "Watchdog state changed"]


@asynccontextmanager
async def watching(
    settings: Settings, port: int, folder: Path, **values: str
) -> AsyncIterator[Watched]:
    """`python -m app.watchdog` with a proxy before each of its three dependencies."""
    fake = FakeApi()
    fake.paths = set()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    api = ("127.0.0.1", server.sockets[0].getsockname()[1])
    async with (
        fault_proxy((settings.postgres_host, settings.postgres_port)) as database,
        fault_proxy((settings.redis_host, settings.redis_port)) as redis,
        fault_proxy(api) as api_proxy,
    ):
        environment = {
            "PATH": os.environ["PATH"],
            "APP_ENV": "test",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": str(database.port),
            "POSTGRES_DB": settings.postgres_db,
            "REDIS_HOST": "127.0.0.1",
            "REDIS_PORT": str(redis.port),
            "WATCHDOG_POSTGRES_PASSWORD": settings.watchdog_postgres_password.get_secret_value(),
            "WATCHDOG_REDIS_PASSWORD": settings.watchdog_redis_password.get_secret_value(),
            "WATCHDOG_API_URL": f"http://127.0.0.1:{api_proxy.port}",
            "WATCHDOG_PORT": str(port),
            "WATCHDOG_INTERVAL_SECONDS": str(INTERVAL),
            "WATCHDOG_LIMIT_SECONDS": str(LIMIT),
            "WATCHDOG_SLOW_SECONDS": "0.3",
            "WATCHDOG_ROUNDS_TO_CHANGE": "2",
            "WATCHDOG_WORKER_START_SECONDS": "0",
            **values,
        }
        log = folder / "watchdog.log"
        with log.open("wb") as output:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "app.watchdog",
                cwd=BACKEND, env=environment, stdout=output, stderr=output,
            )  # fmt: skip
        watched = Watched(port, process, log)
        watched.database, watched.redis, watched.api = database, redis, api_proxy
        watched.fake_api = fake

        async def answers() -> bool:
            with contextlib.suppress(OSError):
                return bool(await watched.states())
            return False

        try:
            await watched.until(answers, 20)
            yield watched
        finally:
            if process.returncode is None:
                process.kill()
            await process.wait()
            server.close()
            capture_process_output("watchdog", log, environment)  # AC-036


def write(engine: Engine, statement: str, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def beat(
    engine: Engine,
    at: datetime | None = None,
    worker: str = "host",
    state: str = "idle",
    started: datetime | None = None,
) -> None:
    now = at or datetime.now(UTC)
    write(
        engine,
        "INSERT INTO worker_heartbeats (worker_id, started_at, last_beat_at, state, state_since)"
        " VALUES (:w, :b, :t, :s, :t) ON CONFLICT (worker_id) DO UPDATE SET last_beat_at = :t",
        w=f"{CANARY}-{worker}",
        b=started or now - timedelta(hours=1),
        s=state,
        t=now,
    )


def all_slots(engine: Engine) -> None:
    for name in ("session-cleanup", "guest-cart-cleanup", "import-file-cleanup"):
        statement = "INSERT INTO job_schedule_slots (schedule_name, slot_start) VALUES (:n, :t)"
        write(engine, statement, n=name, t=datetime.now(UTC))


JOB = (
    "INSERT INTO jobs (job_type, payload, status, run_at, max_attempts, attempts, last_error,"
    " dead_lettered_at, locked_until) VALUES ('demo', '{\"x\": \"zebrafish\"}', :s, :r, 5, :a,"
    " 'zebrafish', :d, :l)"
)


def add_job(engine: Engine, status: str, run_at: datetime, **values: Any) -> None:
    row = {"a": 0, "d": None, "l": None} | values
    write(engine, JOB, s=status, r=run_at, **row)


@pytest.fixture(autouse=True)
async def unused_budgets(database_settings: Settings, live_redis: None) -> None:
    """The assistant tests use up most of today's token budget, which the Watchdog would report."""
    redis = RedisStore(database_settings)
    for pattern in ("eshop:gk:ai:*:day:*", "eshop:gk:out:*:spend:*"):
        async for key in redis.client.scan_iter(match=pattern):
            await redis.client.delete(key)
    await redis.close()


@pytest.fixture
def quiet(clean_tables: Engine) -> Engine:
    """A system where everything is fine."""
    beat(clean_tables)
    all_slots(clean_tables)
    return clean_tables


ALL_OK = dict.fromkeys(
    ("database", "redis", "api", "worker", "queue", "jobs", "dead_letters", "schedules",
     "gatekeeper"), "ok",
)  # fmt: skip


async def test_a_healthy_system_and_its_numbers(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    async with watching(database_settings, free_port, tmp_path) as watched:
        assert await watched.becomes(**ALL_OK) == ALL_OK
        parsed = await watched.metrics()
        assert series(parsed, "eshop_watchdog_state", component="worker", state="ok") == 1
        assert series(parsed, "eshop_jobs_dead_letters") == 0
        assert series(parsed, "eshop_jobs_queue_depth", state="due") == 0
        assert series(parsed, "eshop_workers_alive") == 1
        assert series(parsed, "eshop_sample_ok", source="database") == 1
        assert series(parsed, "eshop_sample_ok", source="budgets") == 1
        assert series(parsed, "eshop_schedule_overdue", schedule="session-cleanup") == 0
        assert series(parsed, "eshop_schedule_overdue", schedule="price-sync") is None
        assert (series(parsed, "eshop_db_server_connections") or 0) >= 1
        assert (series(parsed, "eshop_db_server_connections_limit") or 0) >= 20
        assert (series(parsed, "eshop_worker_last_beat_age_seconds") or 0) < 90
        limit = {"provider": "mock", "budget": "tokens_day"}
        assert series(parsed, "eshop_gatekeeper_budget_limit", **limit) == 200_000
        assert abs(time.time() - await watched.heartbeat()) < 3
        assert (await watched.get("/health/live"))[0] == 200
        assert (await watched.get("/other"))[0] == 404
        assert watched.fake_api.paths == {"/ready"}


SILENT_DATABASE = {
    "database": "failed", "worker": "unknown", "queue": "unknown", "jobs": "unknown",
    "dead_letters": "unknown", "schedules": "unknown", "redis": "ok", "api": "ok",
    "gatekeeper": "ok",
}  # fmt: skip


async def test_a_silent_database_delays_nothing_else_and_heals(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(**ALL_OK)
        watched.database.hung = True
        assert await watched.becomes(**SILENT_DATABASE) == SILENT_DATABASE
        beats = set()
        for _ in range(25):
            beats.add(await watched.heartbeat())
            await asyncio.sleep(0.2)
        assert len(beats) >= 3  # rounds go on: 5 s hold about four of them
        parsed = await watched.metrics()
        assert series(parsed, "eshop_jobs_dead_letters") is None  # not an old number
        assert series(parsed, "eshop_sample_ok", source="database") == 0
        assert series(parsed, "eshop_watchdog_answer_seconds", dependency="database") is None
        assert (await watched.get("/health/live"))[0] == 200
        watched.database.hung = False
        watched.database.cut_all()
        assert await watched.becomes(**ALL_OK) == ALL_OK
        assert watched.process.returncode is None


@pytest.mark.parametrize("fault", ["silent", "drops"])
async def test_redis_silent_or_dropping_connections(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path, fault: str
) -> None:
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(**ALL_OK)
        if fault == "silent":
            watched.redis.hung = True
        else:
            closing = await asyncio.start_server(lambda _, w: w.close(), "127.0.0.1", 0)
            watched.redis._upstream = closing.sockets[0].getsockname()
            watched.redis.cut_all()
        expected = ALL_OK | {"redis": "failed", "gatekeeper": "unknown"}
        assert await watched.becomes(redis="failed", gatekeeper="unknown") == expected


async def test_the_api_not_ready_silent_slow_and_back(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(**ALL_OK)
        watched.fake_api.status = "503 Service Unavailable"
        assert await watched.becomes(api="failed") == ALL_OK | {"api": "failed"}
        watched.fake_api.status, watched.fake_api.delay = "200 OK", 0.45
        await watched.becomes(api="degraded")
        watched.fake_api.delay = 0
        await watched.becomes(api="ok")
        watched.fake_api.status = "504 Gateway Timeout"
        await watched.becomes(api="failed")
        watched.fake_api.status = "200 OK"
        await watched.becomes(api="ok")
        watched.api.hung = True
        await watched.becomes(api="failed")
        parsed = await watched.metrics()
        assert series(parsed, "eshop_jobs_dead_letters") == 0  # what alerts need, without the API
        reasons = [c["reason"] for c in watched.changes() if c["component"] == "api"]
        silent = "PublicPortSilentError"
        assert reasons == [None, "not_ready", "slow", None, silent, None, "timeout"]


async def test_everything_down_from_the_start(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    """The process starts, stays alive and reports, although nothing it watches answers."""
    refused = {"POSTGRES_PORT": "1", "REDIS_PORT": "1"}
    async with watching(database_settings, free_port, tmp_path, **refused) as watched:
        watched.api.hung = True
        found = await watched.becomes(database="failed", redis="failed", api="failed")
        assert found["worker"] == "unknown"
        assert (await watched.get("/health/live"))[0] == 200
        assert json.loads((await watched.get("/status"))[1])["status"] == "failed"


async def test_a_worker_that_stops_or_only_pretends(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    short = {"WATCHDOG_WORKER_SILENT_SECONDS": "4", "WATCHDOG_QUEUE_WAIT_SECONDS": "60"}
    async with watching(database_settings, free_port, tmp_path, **short) as watched:
        beat(quiet)
        await watched.becomes(worker="ok")
        await watched.becomes(worker="failed")  # no beat for four seconds
        beat(quiet, datetime.now(UTC) + timedelta(days=365))
        await asyncio.sleep(3)
        assert (await watched.states())["worker"] == "failed"  # a beat from next year is no beat
        add_job(quiet, "queued", datetime.now(UTC) - timedelta(minutes=5))

        stop = asyncio.Event()

        async def pretend() -> None:
            while not stop.is_set():
                await asyncio.to_thread(beat, quiet)
                await asyncio.sleep(0.2)

        write(quiet, "DELETE FROM worker_heartbeats")
        pretending = asyncio.create_task(pretend())
        try:
            await asyncio.sleep(3)
            found = await watched.states()
            assert (found["worker"], found["queue"]) == ("failed", "degraded")
            write(quiet, "UPDATE jobs SET status = 'succeeded', started_at = now()")
            await watched.becomes(worker="ok", queue="ok")
        finally:
            stop.set()
            await pretending


def workers(parsed: dict[Any, float]) -> tuple[float | None, float | None]:
    return series(parsed, "eshop_workers_alive"), series(parsed, "eshop_workers_silent")


async def test_a_hung_worker_next_to_a_healthy_one(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    now = datetime.now(UTC)
    long_ago = now - timedelta(minutes=10)
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(worker="ok")
        beat(quiet, long_ago, "stopped", "stopped")  # a clean stop is no failure
        beat(quiet, now - timedelta(hours=3), "killed", started=now - timedelta(hours=4))
        await asyncio.sleep(3)
        assert (await watched.states())["worker"] == "ok"  # another one took its place
        assert workers(await watched.metrics()) == (1, 0)
        beat(quiet, long_ago, "hung", "busy")
        await watched.becomes(worker="degraded")
        assert workers(await watched.metrics()) == (1, 1)
        assert (series(await watched.metrics(), "eshop_worker_last_beat_age_seconds") or 0) < 60


async def test_a_new_installation_is_not_called_healthy_or_late(
    clean_tables: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    grace = {"WATCHDOG_WORKER_START_SECONDS": "4"}
    async with watching(database_settings, free_port, tmp_path, **grace) as watched:
        expected = ALL_OK | {"worker": "failed", "schedules": "unknown"}
        assert await watched.becomes(worker="failed", queue="ok") == expected
        assert json.loads((await watched.get("/status"))[1])["status"] == "failed"
        parsed = await watched.metrics()
        assert workers(parsed) == (0, 0)  # says it, while the age has to be absent
        assert series(parsed, "eshop_worker_last_beat_age_seconds") is None
        assert not any(name == "eshop_schedule_overdue" for name, _ in parsed)
        reasons = [c["reason"] for c in watched.changes() if c["component"] == "worker"]
        assert reasons == ["may_be_starting", "never_started"]
        beat(clean_tables, started=datetime.now(UTC))
        await watched.becomes(worker="ok")
        assert (await watched.states())["schedules"] == "unknown"  # its first tick may be next
        beat(clean_tables, worker="older", started=datetime.now(UTC) - timedelta(hours=1))
        write(clean_tables, "DELETE FROM worker_heartbeats WHERE worker_id LIKE '%host'")
        await watched.becomes(schedules="degraded")
        parsed = await watched.metrics()
        assert series(parsed, "eshop_schedule_overdue", schedule="session-cleanup") == 1


async def test_a_full_pool_of_the_application_hides_nothing(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    small = {"database_pool_size": 2, "database_max_overflow": 0}
    application = Database(database_settings.model_copy(update=small))
    async with (
        watching(database_settings, free_port, tmp_path) as watched,
        application.session() as one,
        application.session() as two,
    ):
        for session in (one, two):
            await session.execute(text("LOCK TABLE carts IN ROW EXCLUSIVE MODE"))
        async with application.session() as third:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.5):
                    await third.execute(text("SELECT 1"))
        assert await watched.becomes(**ALL_OK) == ALL_OK
        assert series(await watched.metrics(), "eshop_jobs_dead_letters") == 0
    await application.dispose()


async def test_dead_letters_stay_visible_after_a_retry_and_a_discard(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    """FR-PLAT-014: the number of open letters falls again, the growth does not."""
    now = datetime.now(UTC)
    add_job(quiet, "failed", now, a=5, d=now - timedelta(hours=2))  # an old one is no growth
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(**ALL_OK)
        assert series(await watched.metrics(), "eshop_jobs_dead_letters") == 1
        add_job(quiet, "failed", now, a=5, d=now)
        add_job(quiet, "failed", now, a=5, d=now)
        await watched.becomes(dead_letters="degraded")
        database = Database(database_settings)
        async with database.session() as session:
            for job in (await JobQueue().list_dead_lettered(session)).items:
                if job.id % 2:
                    await JobQueue().discard(session, job.id, None)
                else:
                    await JobQueue().retry(session, job.id, None)
                    await JobQueue().discard(session, job.id, None)
            await session.commit()
        await database.dispose()

        async def none_open() -> bool:
            return series(await watched.metrics(), "eshop_jobs_dead_letters") == 0

        await watched.until(none_open)
        assert series(await watched.metrics(), "eshop_jobs_dead_lettered_last_hour") == 2
        assert (await watched.states())["dead_letters"] == "degraded"


async def test_late_schedules_retries_and_budgets(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    write(quiet, "DELETE FROM job_schedule_slots WHERE schedule_name = 'session-cleanup'")
    for _ in range(5):
        add_job(quiet, "queued", datetime.now(UTC) + timedelta(minutes=5), a=1)
    redis = Redis(
        host=database_settings.redis_host,
        port=database_settings.redis_port,
        username=database_settings.redis_user,
        password=database_settings.redis_password.get_secret_value(),
    )
    key = request_day_key("fixture-shop", time.time())
    await redis.set(key, 9, ex=60)
    policy = {"enabled": True, "requests_per_day": 10}
    provider = {
        "GATEKEEPER_PROVIDERS": json.dumps({"fixture-shop": policy, "off": {}}),
        "INTEGRATION_ENABLED_PROVIDERS": "fixture-shop",
    }
    try:
        async with watching(database_settings, free_port, tmp_path, **provider) as watched:
            found = await watched.becomes(
                schedules="degraded", jobs="degraded", gatekeeper="degraded"
            )
            assert (found["queue"], found["worker"]) == ("ok", "ok")
            parsed = await watched.metrics()
            labels = {"provider": "fixture-shop", "budget": "requests_day"}
            assert series(parsed, "eshop_gatekeeper_budget_used", **labels) == 9
            assert series(parsed, "eshop_gatekeeper_budget_limit", **labels) == 10
            assert not any(("provider", "off") in key for _, key in parsed)
            assert series(parsed, "eshop_schedule_overdue", schedule="session-cleanup") == 1
            assert series(parsed, "eshop_jobs_retrying") == 5
    finally:
        await redis.delete(key)
        await redis.aclose()


async def test_nothing_it_says_holds_personal_data_or_inner_details(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    write(
        quiet,
        "INSERT INTO users (email, display_name, password_hash)"
        " VALUES (:e, 'zebrafish', repeat('x', 97))",
        e=f"{CANARY}@example.com",
    )
    now = datetime.now(UTC)
    add_job(quiet, "failed", now, a=5, d=now)
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(dead_letters="degraded")
        watched.database.hung = watched.redis.hung = watched.api.hung = True
        await watched.becomes(database="failed", redis="failed", api="failed")
        served = "".join([(await watched.get(p))[1] for p in ("/metrics", "/status")])
        output = served + watched.log.read_text()
    secrets = (
        database_settings.watchdog_postgres_password.get_secret_value(),
        database_settings.watchdog_redis_password.get_secret_value(),
    )
    for word in (CANARY, *secrets, "SELECT", str(ADDRESS["postal_code"])):
        assert word not in output
    for word in ("127.0.0.1", "eshop_watchdog:", "Error", "timeout", "postgresql"):
        assert word not in served


async def test_one_line_for_each_change_and_none_between(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    patient = {
        "WATCHDOG_INTERVAL_SECONDS": "2.1",  # a busy machine must not look like a slow system
        "WATCHDOG_LIMIT_SECONDS": "2",
        "WATCHDOG_SLOW_SECONDS": "1.9",
    }
    async with watching(database_settings, free_port, tmp_path, **patient) as watched:
        await watched.becomes(**ALL_OK)
        await asyncio.sleep(3)
        assert len(watched.changes()) == len(ALL_OK)
        watched.fake_api.status = "503 Service Unavailable"
        await watched.becomes(api="failed")
        await asyncio.sleep(3)
        assert len(watched.changes()) == len(ALL_OK) + 1
    last = watched.changes()[-1]
    assert (last["level"], last["component"], last["service"]) == (
        "WARNING", "api", "eshop-watchdog",
    )  # fmt: skip
    assert (last["state_before"], last["state"], last["reason"]) == ("ok", "failed", "not_ready")


@pytest.mark.parametrize("silent", [False, True])
async def test_it_stops_quickly_also_when_nothing_answers(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path, silent: bool
) -> None:
    async with watching(database_settings, free_port, tmp_path) as watched:
        await watched.becomes(**ALL_OK)
        if silent:
            watched.database.hung = watched.redis.hung = watched.api.hung = True
            await watched.becomes(database="failed")
        started = time.monotonic()
        watched.process.send_signal(signal.SIGTERM)
        assert await asyncio.wait_for(watched.process.wait(), 8) == 0
        assert time.monotonic() - started < 5
    assert "Watchdog shut down" in watched.log.read_text()


async def test_a_port_in_use_ends_the_process(
    quiet: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    """Without its port nobody hears it; the orchestrator has to see that."""
    server = await asyncio.start_server(lambda *_: None, "127.0.0.1", free_port)
    environment = {
        "PATH": os.environ["PATH"],
        "WATCHDOG_POSTGRES_PASSWORD": "x",
        "WATCHDOG_REDIS_PASSWORD": "x",
        "WATCHDOG_PORT": str(free_port),
    }
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.watchdog", cwd=BACKEND, env=environment,
            stdout=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        assert await asyncio.wait_for(process.wait(), 20) == 1
    finally:
        server.close()
