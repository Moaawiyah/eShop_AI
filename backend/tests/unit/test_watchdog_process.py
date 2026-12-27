"""The parts of the Watchdog without a database: probes, report, settings, start (SHOP-090)."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from app.core.telemetry import catalog
from app.handlers import build_schedules
from app.watchdog import launch
from app.watchdog.checks import Round
from app.watchdog.launch import account_problems
from app.watchdog.probes import STILL_BUSY, TIMEOUT, Answer, Probe
from app.watchdog.report import Report
from app.watchdog.schedules import watched_schedules
from app.watchdog.settings import WatchdogProcessSettings
from app.watchdog.states import State, Tracker, Verdict

Make = Callable[..., Settings]
OWN = {"watchdog_postgres_password": "own-1", "watchdog_redis_password": "own-2"}
EMPTY = Round(Answer(True), Answer(None, error="x"), Answer(True), Answer([]), Answer(True))
CANARY = "zebrafish"


@pytest.mark.anyio
async def test_a_late_probe_costs_its_limit_and_is_not_asked_twice() -> None:
    calls = 0
    release = asyncio.Event()

    async def stubborn() -> bool:
        nonlocal calls
        calls += 1
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue  # like a driver that is still cleaning up
        return True

    probe = Probe(stubborn, 0.05)
    started = time.monotonic()
    errors = [(await probe.answer()).error for _ in range(2)]
    release.set()  # first, or a failure below would hang on the stubborn task
    assert errors == [TIMEOUT, STILL_BUSY]
    assert time.monotonic() - started < 0.5
    assert calls == 1
    await asyncio.sleep(0)
    assert (await probe.answer()).value is True


@pytest.mark.anyio
async def test_a_failed_probe_reports_the_type_only(caplog: pytest.LogCaptureFixture) -> None:
    async def fail() -> bool:
        raise ValueError(CANARY)

    answer = await Probe(fail, 1).answer()
    assert (answer.value, answer.error) == (None, "ValueError")
    assert CANARY not in caplog.text


@pytest.mark.anyio
async def test_an_error_after_the_limit_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    async def fail_late() -> bool:
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            raise ValueError(CANARY) from None
        return True

    assert (await Probe(fail_late, 0.02).answer()).error == TIMEOUT
    await asyncio.sleep(0.02)
    import gc

    gc.collect()
    assert CANARY not in caplog.text


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def trackers(state: State) -> dict[str, Tracker]:
    tracker = Tracker(2, now=0)
    for _ in range(2):
        tracker.observe(Verdict(state, "secret-reason"), 0)
    return {"database": tracker}


def test_the_heartbeat_outlives_the_numbers_and_liveness_ends() -> None:
    clock = Clock()
    report = Report(15, 3, clock)
    assert report.reading() == {}
    assert report.liveness()[0] is HTTPStatus.OK  # starting
    report.complete(EMPTY, trackers(State.FAILED))
    assert report.liveness()[0] is HTTPStatus.OK  # a failed dependency is no reason to restart
    assert len(report.reading()) > 1
    clock.now += 49
    assert set(report.reading()) == {(catalog.WATCHDOG_LAST_ROUND, ())}
    assert report.liveness()[0] is HTTPStatus.SERVICE_UNAVAILABLE
    assert json.loads(report.status()[1]) == {
        "status": "unknown",
        "last_round_at": None,
        "components": {},
    }


def test_liveness_ends_when_the_first_round_never_completes() -> None:
    clock = Clock()
    report = Report(15, 3, clock)
    clock.now += 49
    assert report.liveness()[0] is HTTPStatus.SERVICE_UNAVAILABLE


def test_the_status_document_holds_states_and_times_only() -> None:
    report = Report(15, 3, Clock())
    report.complete(EMPTY, trackers(State.DEGRADED))
    status, body = report.status()
    document = json.loads(body)
    assert (status, document["status"]) == (HTTPStatus.OK, "degraded")
    assert set(document) == {"status", "last_round_at", "components"}
    assert set(document["components"]["database"]) == {"state", "since"}
    assert b"secret-reason" not in body


def test_every_state_of_a_component_is_a_series() -> None:
    report = Report(15, 3, Clock())
    report.complete(EMPTY, trackers(State.FAILED))
    values = {
        dict(labels)["state"]: value
        for (metric, labels), value in report.reading().items()
        if metric is catalog.WATCHDOG_STATE
    }
    assert values == {"ok": 0, "degraded": 0, "failed": 1, "unknown": 0}


def test_the_watched_schedules_are_those_of_the_worker(make_settings: Make) -> None:
    for settings in (
        make_settings(),
        make_settings(
            schedule_price_sync_enabled=True,
            schedule_price_sync_interval_seconds=61,
            schedule_session_cleanup_enabled=False,
            schedule_guest_cart_cleanup_interval_seconds=62,
            schedule_import_file_cleanup_interval_seconds=63,
        ),
    ):
        expected = [(s.name, s.interval_seconds, s.enabled) for s in build_schedules(settings)]
        watched = watched_schedules(settings)
        assert [(s.name, s.interval_seconds, s.enabled) for s in watched] == expected


@pytest.mark.parametrize(
    ("values", "setting"),
    [
        ({"watchdog_postgres_password": ""}, "WATCHDOG_POSTGRES_PASSWORD"),
        ({"watchdog_redis_password": ""}, "WATCHDOG_REDIS_PASSWORD"),
        ({"watchdog_postgres_user": "eshop_app"}, "WATCHDOG_POSTGRES_USER"),
        ({"watchdog_postgres_user": "eshop_migrator"}, "WATCHDOG_POSTGRES_USER"),
        ({"watchdog_postgres_user": "eshop_mcp_reader"}, "WATCHDOG_POSTGRES_USER"),
        ({"watchdog_postgres_user": "postgres"}, "WATCHDOG_POSTGRES_USER"),
        ({"watchdog_redis_user": "eshop_app"}, "WATCHDOG_REDIS_USER"),
    ],
)
def test_it_needs_accounts_of_its_own(
    make_settings: Make, values: dict[str, str], setting: str
) -> None:
    assert account_problems(make_settings(**OWN)) == []
    problems = account_problems(make_settings(**(OWN | values)))
    assert len(problems) == 1
    assert problems[0].startswith(setting)


def test_without_an_account_it_stops_and_says_why(
    monkeypatch: pytest.MonkeyPatch, make_settings: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(launch, "WatchdogProcessSettings", make_settings)
    assert launch.main() == launch.REFUSED
    assert "WATCHDOG_POSTGRES_PASSWORD is not set" in capsys.readouterr().out


def test_production_starts_without_a_secret_of_the_application(make_settings: Make) -> None:
    """Everything that makes `Settings` ask for a secret is on; the shared, open values are set."""
    values: dict[str, Any] = {
        "app_env": "production",
        "allowed_origins": ["https://shop.example"],
        "session_cookie_secure": True,
        "admin_mfa_required": True,
        "feature_ai_assistant": True,
        "feature_external_llm": True,
        "llm_provider": "anthropic",
        "feature_notifications": True,
        "mail_catcher_host": "localhost",
    }
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)
    settings = WatchdogProcessSettings(_env_file=None, **values)
    assert len(account_problems(settings)) == 2  # its own are asked for all the same
    own = WatchdogProcessSettings(_env_file=None, **values, **OWN)
    assert account_problems(own) == []
    with pytest.raises(ValidationError):  # the other checks stay
        WatchdogProcessSettings(_env_file=None, **(values | {"app_debug": True}))


@pytest.mark.parametrize(
    "values",
    [
        {"watchdog_limit_seconds": 15.0},
        {"watchdog_slow_seconds": 3.0},
        {"watchdog_rounds_to_change": 1},
        {"watchdog_interval_seconds": 0},
        {"watchdog_api_url": "http://user:pass@backend:8000"},
        {"watchdog_api_url": "http://backend:8000/admin"},
        {"watchdog_api_url": "file:///etc/passwd"},
        {"watchdog_api_url": "http://backend:port"},
        {"watchdog_postgres_user": "x'; drop table jobs"},
    ],
)
def test_invalid_settings_stop_the_start(make_settings: Make, values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_no_business_module_or_provider_library_is_loaded() -> None:
    """The import contract, checked in a real interpreter: also what a dependency pulls in."""
    code = (
        "import sys, app.watchdog.launch\n"
        "bad = ('app.modules', 'app.integrations', 'app.api', 'fastapi', 'anthropic', 'langgraph',"
        " 'mcp', 'PIL')\n"
        "print([m for m in sys.modules if m.startswith(bad)])"
    )
    result = subprocess.run(  # noqa: S603 - fixed code
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
        timeout=60,
    )
    assert result.stdout.strip() == "[]"


def test_the_state_change_line_uses_no_reserved_log_field() -> None:
    record = logging.LogRecord("", 0, "", 0, "", None, None)
    assert not {"component", "state_before", "state", "reason"} & set(vars(record))
