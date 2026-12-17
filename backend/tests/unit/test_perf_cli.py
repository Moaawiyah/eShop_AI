"""CLI refusals: performance data never goes into the demo or production database."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.settings import Settings
from perf import cli
from perf.guard import RefusedError, ensure_clearable, ensure_perf_target
from tests.conftest import set_shared_environment_secrets


def explode(*_: object, **__: object) -> None:
    raise AssertionError("the database must not be touched")


@pytest.fixture(autouse=True)
def no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "Database", explode)


@pytest.mark.parametrize("command", ["load", "benchmark"])
def test_refuses_non_perf_database(
    command: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("POSTGRES_DB", "eshop")
    with caplog.at_level(logging.ERROR):
        assert cli.main([command]) == 1
    assert "does not end in '_perf'" in caplog.text


def test_refuses_production(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("POSTGRES_DB", "eshop_perf")
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("REDIS_PASSWORD", "x")  # a valid production configuration
    set_shared_environment_secrets(monkeypatch)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://shop.example.test")
    with caplog.at_level(logging.ERROR):
        assert cli.main(["load"]) == 1
    assert "production" in caplog.text


def test_invalid_configuration_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_DB", "Not-Valid!")
    assert cli.main(["load"]) == 1


def test_guard_accepts_only_perf_databases(make_settings: Callable[..., Settings]) -> None:
    ensure_perf_target(make_settings(postgres_db="eshop_perf"))
    ensure_perf_target(make_settings(postgres_db="eshop_perf", postgres_host="postgres"))
    with pytest.raises(RefusedError):
        ensure_perf_target(make_settings(postgres_db="eshop_test"))


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        (
            {"app_env": "staging", "allowed_origins": ["https://shop.example.test"]},
            "APP_ENV is staging",
        ),
        ({"postgres_host": "db.example.test"}, "not the local database"),
        ({"postgres_host": "10.0.0.5"}, "not the local database"),
    ],
)
def test_guard_refuses_shared_environments_and_remote_hosts(
    make_settings: Callable[..., Settings], overrides: dict[str, object], reason: str
) -> None:
    with pytest.raises(RefusedError, match=reason):
        ensure_perf_target(make_settings(postgres_db="eshop_perf", **overrides))


@pytest.mark.parametrize(
    "argv", [[], ["unknown"], ["generate", "--bogus"], ["load", "--input", "x"]]
)
def test_unknown_arguments_exit_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == 2


def test_invalid_size_exits_2() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["generate", "--products", "3"])
    assert exit_info.value.code == 2


def test_generate_writes_files(tmp_path: Path) -> None:
    out = tmp_path / "data"
    assert cli.main(["generate", "--output", str(out), "--products", "40", "--orders", "5"]) == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "customers.jsonl",
        "manifest.json",
        "orders.jsonl",
        "products.jsonl",
    ]


class _NamedDatabase:
    """Minimal session stand-in answering `SELECT current_database()`."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def execute(self, _statement: object) -> _NamedDatabase:
        return self

    def scalar_one(self) -> str:
        return self.name


@pytest.mark.anyio
@pytest.mark.parametrize("name", ["eshop", "postgres", "eshop_perf_backup", "test"])
async def test_clear_refuses_other_connected_databases(name: str) -> None:
    with pytest.raises(RefusedError, match="refusing to clear"):
        await ensure_clearable(_NamedDatabase(name))  # type: ignore[arg-type]


@pytest.mark.anyio
@pytest.mark.parametrize("name", ["eshop_perf", "eshop_perfgen_test"])
async def test_clear_allows_perf_and_test_databases(name: str) -> None:
    await ensure_clearable(_NamedDatabase(name))  # type: ignore[arg-type]
