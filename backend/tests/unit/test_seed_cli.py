"""Demo seed command: arguments and refusals, no database needed (SHOP-025)."""

from __future__ import annotations

import logging

import pytest

from app import seed
from app.core.settings import Settings


def _no_database(*_: object, **__: object) -> None:
    raise AssertionError("the database must not be touched")


def _patch(monkeypatch: pytest.MonkeyPatch, **updates: str) -> None:
    settings = Settings(_env_file=None).model_copy(update=updates)
    monkeypatch.setattr(seed, "get_settings", lambda: settings)
    monkeypatch.setattr(seed, "configure_logging", lambda *_: None)
    monkeypatch.setattr(seed, "Database", _no_database)


@pytest.mark.parametrize("argv", [[], ["unknown"], ["demo", "extra"], ["--force"]])
def test_bad_arguments_exit_with_usage(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        seed.main(argv)
    assert exit_info.value.code == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_refuses_production(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch, app_env="production")
    with caplog.at_level(logging.ERROR):
        assert seed.main(["demo"]) == seed.EXIT_REFUSED
    assert "production" in caplog.text


def test_refuses_performance_database(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch, postgres_db="eshop_perf")
    with caplog.at_level(logging.ERROR):
        assert seed.main(["demo"]) == seed.EXIT_REFUSED
    assert "performance" in caplog.text


def test_allows_development_database() -> None:
    settings = Settings(_env_file=None).model_copy(update={"postgres_db": "eshop_test"})
    assert seed.refusal_reason(settings) is None
