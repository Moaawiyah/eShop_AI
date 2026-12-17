"""Runtime refusal of LangSmith/LangChain tracing in every entry point (ADR-0020, T-10)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from app.core.tracing_guard import (
    TRACING_CREDENTIAL_VARIABLES,
    TRACING_FLAG_VARIABLES,
    assert_tracing_disabled,
    tracing_problems,
)

SECRET = "unit-never-print-this-value"  # placeholder, not a credential
ALL = (*TRACING_FLAG_VARIABLES, *TRACING_CREDENTIAL_VARIABLES)


def test_covers_the_seven_documented_variables() -> None:
    assert set(ALL) == {
        "LANGSMITH_TRACING",
        "LANGCHAIN_TRACING_V2",
        "LANGCHAIN_TRACING",
        "LANGSMITH_API_KEY",
        "LANGCHAIN_API_KEY",
        "LANGSMITH_ENDPOINT",
        "LANGCHAIN_ENDPOINT",
    }


@pytest.mark.parametrize("name", ALL)
def test_settings_refuse_each_variable_and_never_print_the_value(
    name: str, monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    value = "true" if name in TRACING_FLAG_VARIABLES else SECRET
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as caught:
        make_settings()
    text = str(caught.value)
    assert name in text
    assert SECRET not in text


@pytest.mark.parametrize("name", TRACING_FLAG_VARIABLES)
@pytest.mark.parametrize("value", ["true", "TRUE", "1", "yes", "on", " True ", "anything"])
def test_truthy_flags_are_refused(name: str, value: str) -> None:
    assert tracing_problems({name: value}) == [name]


@pytest.mark.parametrize("name", TRACING_FLAG_VARIABLES)
@pytest.mark.parametrize("value", ["false", "FALSE", "0", "no", "off", "", "  "])
def test_explicit_off_flags_start(name: str, value: str) -> None:
    assert tracing_problems({name: value}) == []


@pytest.mark.parametrize("name", TRACING_CREDENTIAL_VARIABLES)
def test_credentials_and_endpoints_refused_even_with_a_false_flag(name: str) -> None:
    assert tracing_problems({"LANGSMITH_TRACING": "false", name: SECRET}) == [name]
    assert tracing_problems({name: "  "}) == []


def test_every_offender_is_named_and_values_are_not() -> None:
    env = {"LANGSMITH_TRACING": "true", "LANGCHAIN_API_KEY": SECRET}
    with pytest.raises(ValueError, match="LANGSMITH_TRACING, LANGCHAIN_API_KEY") as caught:
        assert_tracing_disabled(env)
    assert SECRET not in str(caught.value)
    assert "true" not in str(caught.value)


def test_default_environment_starts(make_settings: Callable[..., Settings]) -> None:
    make_settings()  # conftest sets the flags to "false" and removes the keys


def test_mcp_server_refuses_before_loading_settings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    monkeypatch.setenv("LANGCHAIN_ENDPOINT", SECRET)
    assert runner.main() == 2
    err = capsys.readouterr().err
    assert "LANGCHAIN_ENDPOINT" in err
    assert SECRET not in err


def test_worker_and_api_fail_at_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import worker
    from app.core.settings import get_settings
    from app.main import create_app

    monkeypatch.setenv("LANGSMITH_API_KEY", SECRET)
    with pytest.raises(ValidationError) as caught:
        worker.main(["--healthcheck"])
    assert SECRET not in str(caught.value)
    get_settings.cache_clear()
    with pytest.raises(ValidationError):
        create_app()
