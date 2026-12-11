"""Operator command: arguments, password input and environment refusals (SHOP-040)."""

from __future__ import annotations

import logging

import pytest

from app import manage
from app.core.settings import Settings


def _no_database(*_: object, **__: object) -> None:
    raise AssertionError("the database must not be touched")


def _patch(monkeypatch: pytest.MonkeyPatch, **updates: object) -> None:
    settings = Settings(_env_file=None).model_copy(update=updates)
    monkeypatch.setattr(manage, "get_settings", lambda: settings)
    monkeypatch.setattr(manage, "configure_logging", lambda *_: None)
    monkeypatch.setattr(manage, "Database", _no_database)


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["unknown"],
        ["create-admin"],
        ["create-admin", "--email", "a@example.com"],  # display name missing
        ["create-admin", "--email", "a@example.com", "--display-name", "A", "--password", "x"],
        ["grant-role", "--email", "a@example.com", "--role", "customer"],
        ["grant-role", "--email", "a@example.com"],
    ],
)
def test_bad_arguments_exit_with_usage(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """There is deliberately no `--password` option: it would leak into the process list."""
    with pytest.raises(SystemExit) as exit_info:
        manage.main(argv)
    assert exit_info.value.code == 2
    assert "usage" in capsys.readouterr().err.lower()


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_shared_environments_need_explicit_confirmation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, environment: str
) -> None:
    _patch(monkeypatch, app_env=environment)
    monkeypatch.setenv(manage.PASSWORD_VARIABLE, "a long enough passphrase 123")
    argv = ["create-admin", "--email", "a@example.com", "--display-name", "A"]
    with caplog.at_level(logging.ERROR):
        assert manage.main(argv) == manage.EXIT_REFUSED
    assert environment in caplog.text
    assert "--confirm-shared-environment" in caplog.text


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_environments_need_no_confirmation(environment: str) -> None:
    settings = Settings(_env_file=None).model_copy(update={"app_env": environment})
    assert manage.refusal_reason(settings, confirmed=False) is None


def test_confirmation_lifts_the_refusal() -> None:
    settings = Settings(_env_file=None).model_copy(update={"app_env": "production"})
    assert manage.refusal_reason(settings, confirmed=True) is None


def test_the_password_comes_from_the_environment_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(manage.PASSWORD_VARIABLE, "from-the-environment-123")
    monkeypatch.setattr(manage.getpass, "getpass", lambda *_: pytest.fail("must not prompt"))
    assert manage.read_password() == "from-the-environment-123"


def test_the_password_prompt_is_hidden_and_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(manage.PASSWORD_VARIABLE, raising=False)
    answers = iter(["typed passphrase 123", "typed passphrase 123"])
    monkeypatch.setattr(manage.getpass, "getpass", lambda *_: next(answers))
    assert manage.read_password() == "typed passphrase 123"


def test_a_mismatched_prompt_is_rejected(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch)
    monkeypatch.delenv(manage.PASSWORD_VARIABLE, raising=False)
    answers = iter(["first passphrase 123", "second passphrase 123"])
    monkeypatch.setattr(manage.getpass, "getpass", lambda *_: next(answers))
    argv = ["create-admin", "--email", "a@example.com", "--display-name", "A"]
    with caplog.at_level(logging.ERROR):
        assert manage.main(argv) == manage.EXIT_INVALID
    assert "passphrase" not in caplog.text  # values are never echoed


@pytest.mark.parametrize(
    "argv",
    [
        ["create-admin", "--email", "not-an-email", "--display-name", "A"],
        ["create-admin", "--email", "a@example.com", "--display-name", ""],
        ["create-admin", "--email", "a@example.com", "--display-name", "x" * 81],
        ["grant-role", "--email", "not-an-email", "--role", "administrator"],
    ],
)
def test_invalid_input_exits_with_code_2(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    _patch(monkeypatch)
    monkeypatch.setenv(manage.PASSWORD_VARIABLE, "a long enough passphrase 123")
    assert manage.main(argv) == manage.EXIT_INVALID
