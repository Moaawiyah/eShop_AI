"""What Prometheus really gets from the API, the worker and the Watchdog after traffic full of
marker values: none of them (condition 6 for the metrics Services, docs/SECURITY.md 16.1)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.core.telemetry import metrics
from app.core.telemetry.catalog import API_METRICS, WATCHDOG_METRICS, WORKER_METRICS, Metric
from app.database.engine import Database
from app.worker import run_worker
from tests.integration.assistant_support import ask
from tests.integration.auth_support import register, sign_in
from tests.integration.commerce_support import ADDRESS, paid_order, seed_products
from tests.integration.reset_support import CONFIRM, REQUEST, reset_settings
from tests.integration.test_telemetry_system import observed, observed_app, scrape
from tests.integration.test_watchdog_system import watching
from tests.telemetry_support import parse, series

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.loopback,
    pytest.mark.usefixtures("live_redis", "watchdog_accounts"),
]
MARK = "quokka"  # in every value below
EMAIL = f"{MARK}@example.com"
PASSWORD = f"{MARK} passphrase 77 long"
TOKEN = f"{MARK}Token0123456789abcdefghijklmnop"
CHAT = f"My name is {MARK} and I live at 7 {MARK} Lane, show me a laptop"
MODEL_KEY = f"sk-ant-{MARK}-0000"
IMAGE = f"https://img.example.test/{MARK}.png?sig={TOKEN}"
WORD = re.compile(
    r"[a-zA-Z0-9_./{}+ -]{1,80}"
)  # what a label value may look like: no @, ?, :, =, %


@pytest.fixture(autouse=True)
def _metrics_off_afterwards() -> Iterator[None]:
    yield
    metrics.use(None)


def private(settings: Settings, *seen: str) -> set[str]:
    """The marker, what the server made up for this customer, and the passwords of the processes."""
    fixed = {MARK, str(ADDRESS["postal_code"]), "SELECT", *seen}
    passwords = (
        settings.postgres_password, settings.redis_password,
        settings.watchdog_postgres_password, settings.watchdog_redis_password,
    )  # fmt: skip
    return fixed | {password.get_secret_value() for password in passwords}


def check(exposition: str, words: set[str]) -> None:
    assert "" not in words
    assert [word for word in words if word.lower() in exposition.lower()] == []
    labels = {value for _, pairs in parse(exposition) for _, value in pairs}
    assert labels
    assert [value for value in labels if not WORD.fullmatch(value)] == []
    assert [value for value in labels if re.search(r"\d{5}|[0-9a-f]{16}", value)] == []  # IDs


def complete(exposition: str, served: tuple[Metric, ...]) -> None:
    """Every metric of the process has a value, so the check above has looked at all of them."""
    names = {name for name, _ in parse(exposition)}
    assert [m.name for m in served if not {m.name, f"{m.name}_count"} & names] == []


async def traffic(settings: Settings, port: int, cheap: int) -> tuple[str, set[str]]:
    """A customer with marker values everywhere, and what the API then says about it."""
    async with observed_app(settings, port) as (_, client):
        headers = {"User-Agent": MARK, "Referer": IMAGE, "Authorization": f"Bearer {TOKEN}"}
        assert (await register(client, EMAIL, PASSWORD)).status_code == 202
        assert (await sign_in(client, EMAIL, f"wrong {PASSWORD}")).status_code == 401
        assert (await sign_in(client, EMAIL, PASSWORD)).status_code == 200
        csrf = (await client.get("/api/v1/auth/csrf")).json()["csrf_token"]
        seen = {csrf, client.cookies["eshop_session"]}
        for path in ("products", "search", f"products/{MARK}", f"{MARK}/{EMAIL}", "orders"):
            await client.get(
                f"/api/v1/{path}", params={"q": EMAIL, "token": TOKEN}, headers=headers
            )
        found = await client.get("/api/v1/products", params={"q": EMAIL}, headers=headers)
        assert found.status_code == 200
        await client.request(MARK.upper(), f"/{MARK}", headers=headers)
        address = {**ADDRESS, "line1": f"7 {MARK} Lane", "city": MARK}
        order = await paid_order(client, cheap, shipping_address=address)
        seen.add(str(order["order_number"]))
        answer = await ask(client, CHAT)
        assert answer.status_code == 200
        seen.add(answer.json()["conversation_id"])
        assert (await client.post(REQUEST, json={"email": EMAIL})).status_code == 202
        await client.post(CONFIRM, json={"token": TOKEN, "password": PASSWORD})
        await asyncio.sleep(1.2)
        return await scrape(port), seen


def broken_jobs(engine: Engine) -> None:
    """Jobs that fail for good, with markers in their content and in their last error."""
    row = "INSERT INTO jobs (job_type, payload, status, run_at, max_attempts, attempts, last_error"
    values = f'\'{{"url": "{IMAGE}"}}\''
    with engine.begin() as connection:
        for kind in ("import_products", f"{MARK}.{EMAIL}"):
            sql = f"{row}) VALUES (:k, {values}, 'queued', now(), 1, 0, :e)"
            connection.execute(text(sql.replace(":k", "'" + kind + "'")), {"e": f"{MARK} {TOKEN}"})
        sql = (
            f"{row}, dead_lettered_at) VALUES ('demo', {values}, 'failed', now(), 1, 1, :e, now())"
        )
        connection.execute(text(sql), {"e": f"{MARK} {TOKEN}"})
        beat = "INSERT INTO worker_heartbeats VALUES (:w, now(), now(), 'idle', now())"
        connection.execute(text(beat), {"w": f"{MARK}-worker"})


async def test_no_process_tells_prometheus_anything_private(
    clean_tables: Engine, database_settings: Settings, free_port: int, tmp_path: Path
) -> None:
    settings = reset_settings(database_settings, llm_api_key=MODEL_KEY, tracing_enabled=False)
    direct = Database(settings)
    async with direct.session() as session:
        seed = await seed_products(session)
    await direct.dispose()
    exposition, seen = await traffic(settings, free_port, seed.cheap)
    words = private(settings, *seen)
    check(exposition, words)
    complete(exposition, API_METRICS)
    parsed = parse(exposition)
    assert series(parsed, "eshop_checkouts_total", outcome="paid") == 1
    assert series(parsed, "eshop_assistant_turns_total", outcome="ok") == 1

    broken_jobs(clean_tables)
    worker_settings = observed(
        settings, worker_metrics_port=free_port, job_poll_interval_seconds=0.05,
        worker_heartbeat_file=str(tmp_path / "beat"), shutdown_timeout_seconds=5,
    )  # fmt: skip
    stop = asyncio.Event()
    task = asyncio.create_task(run_worker(worker_settings, stop))
    failed = {"job_type": "import_products", "outcome": "failed"}
    try:
        async with asyncio.timeout(20):
            while not series(parsed, "eshop_jobs_finished_total", **failed):
                await asyncio.sleep(0.3)
                assert not task.done(), "the worker stopped"
                parsed = parse(await scrape(free_port))
        await asyncio.sleep(1)  # the mails with the address and the token
        exposition = await scrape(free_port)
        check(exposition, words)
        complete(exposition, WORKER_METRICS)
    finally:
        stop.set()
        await asyncio.wait_for(task, 15)

    async with watching(settings, free_port, tmp_path) as watched:
        await watched.becomes(dead_letters="degraded")
        exposition = (await watched.get("/metrics"))[1]
    check(exposition, words)
    complete(exposition, WATCHDOG_METRICS)
    assert (series(parse(exposition), "eshop_jobs_dead_letters") or 0) >= 2


async def test_the_check_finds_each_kind_of_private_value(database_settings: Settings) -> None:
    words = private(database_settings, "session-value")
    for value in (EMAIL, PASSWORD, TOKEN, CHAT, MODEL_KEY, IMAGE, "session-value", "ada@x.test",
                  "a?b=c", f"{datetime.now(UTC):%Y%m%d}", "3f2a9c0de41b77aa"):  # fmt: skip
        line = f'eshop_x_total{{route="{value}"}} 1\n'
        with pytest.raises(AssertionError):
            check(f"# TYPE eshop_x_total counter\n{line}", words)
    with pytest.raises(AssertionError):
        complete("eshop_db_pool_limit 1\n", WORKER_METRICS)
    check('# TYPE eshop_x_total counter\neshop_x_total{route="/api/v1/x/{slug}"} 1\n', words)
