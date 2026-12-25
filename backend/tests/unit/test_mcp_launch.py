"""Start-up refusals of the external MCP server (SHOP-073, ADR-0021): flag, environment, token."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.settings import Settings
from app.mcp_server.launch import CLIENT_TOKEN_VARIABLE, LaunchRefusedError, check_launch
from tests.log_leak_capture import capture_process_output

BACKEND = Path(__file__).resolve().parents[2]
TOKEN = "unit-AbCdEfGhIjKlMnOpQrStUvWx0123456789"  # placeholder, not a credential
OTHER = "unit-ZyXwVuTsRqPoNmLkJiHgFeDc9876543210"


def settings_with(make_settings: Callable[..., Settings], **values: object) -> Settings:
    base: dict[str, object] = {
        "feature_external_mcp": True,
        "mcp_access_token": TOKEN,
        "mcp_postgres_password": "unit-mcp-role-password-placeholder",
        "postgres_password": "unit-app-password-placeholder",
        "postgres_migration_password": "unit-migrator-password-placeholder",
    }
    env = values.pop("app_env", None)
    settings = make_settings(**{**base, **values})
    # Shared environments need their own mandatory settings; only the name matters here.
    return settings.model_copy(update={"app_env": env}) if env else settings


def test_launch_accepts_a_matching_token(make_settings: Callable[..., Settings]) -> None:
    check_launch(settings_with(make_settings), {CLIENT_TOKEN_VARIABLE: TOKEN})


@pytest.mark.parametrize(
    ("values", "environ", "message"),
    [
        ({"feature_external_mcp": False}, {CLIENT_TOKEN_VARIABLE: TOKEN}, "FEATURE_EXTERNAL_MCP"),
        ({"mcp_access_token": ""}, {CLIENT_TOKEN_VARIABLE: TOKEN}, "MCP_ACCESS_TOKEN is not set"),
        ({"mcp_access_token": "a" * 40}, {CLIENT_TOKEN_VARIABLE: "a" * 40}, "distinct"),
        ({"mcp_access_token": "ab" * 20}, {CLIENT_TOKEN_VARIABLE: "ab" * 20}, "distinct"),
        ({"app_env": "test"}, {CLIENT_TOKEN_VARIABLE: TOKEN}, "APP_ENV"),
        ({"mcp_access_token": "short"}, {CLIENT_TOKEN_VARIABLE: "short"}, "at least 32"),
        ({}, {}, f"{CLIENT_TOKEN_VARIABLE} is not set"),
        ({}, {CLIENT_TOKEN_VARIABLE: OTHER}, "does not match"),
        ({}, {CLIENT_TOKEN_VARIABLE: TOKEN[:-1]}, "does not match"),
        ({"app_env": "staging"}, {CLIENT_TOKEN_VARIABLE: TOKEN}, "APP_ENV"),
        ({"app_env": "production"}, {CLIENT_TOKEN_VARIABLE: TOKEN}, "APP_ENV"),
    ],
)
def test_launch_refusals_never_contain_a_secret(
    make_settings: Callable[..., Settings],
    values: dict[str, object],
    environ: dict[str, str],
    message: str,
) -> None:
    with pytest.raises(LaunchRefusedError) as caught:
        check_launch(settings_with(make_settings, **values), environ)
    assert message in str(caught.value)
    for secret in (TOKEN, OTHER, "short", "a" * 40, *environ.values()):
        if len(secret) > 5:
            assert secret not in str(caught.value)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"mcp_postgres_password": ""}, "MCP_POSTGRES_PASSWORD is not set"),
        ({"mcp_postgres_user": "eshop_app"}, "dedicated role"),
        ({"mcp_postgres_user": "eshop_migrator"}, "dedicated role"),
        ({"mcp_postgres_password": "unit-app-password-placeholder"}, "must differ"),
        ({"mcp_postgres_password": "unit-migrator-password-placeholder"}, "must differ"),
    ],
)
def test_launch_refuses_a_missing_or_reused_database_role(
    make_settings: Callable[..., Settings], values: dict[str, object], message: str
) -> None:
    with pytest.raises(LaunchRefusedError) as caught:
        check_launch(settings_with(make_settings, **values), {CLIENT_TOKEN_VARIABLE: TOKEN})
    assert message in str(caught.value)
    assert "placeholder" not in str(caught.value)


def run_server(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        cwd=BACKEND,
        env={"PATH": "/usr/bin:/bin", "APP_ENV": "development", **env},
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    capture_process_output("mcp-server", result.stdout + result.stderr, env)  # AC-036
    return result


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"MCP_ACCESS_TOKEN": TOKEN, CLIENT_TOKEN_VARIABLE: TOKEN}, "FEATURE_EXTERNAL_MCP"),
        ({"FEATURE_EXTERNAL_MCP": "true", CLIENT_TOKEN_VARIABLE: TOKEN}, "MCP_ACCESS_TOKEN"),
        (
            {"FEATURE_EXTERNAL_MCP": "true", "MCP_ACCESS_TOKEN": "tooshort"},
            "at least 32",
        ),
        (
            {
                "FEATURE_EXTERNAL_MCP": "true",
                "MCP_ACCESS_TOKEN": TOKEN,
                CLIENT_TOKEN_VARIABLE: OTHER,
            },
            "does not match",
        ),
        (
            {
                "FEATURE_EXTERNAL_MCP": "true",
                "MCP_ACCESS_TOKEN": TOKEN,
                CLIENT_TOKEN_VARIABLE: TOKEN,
            },
            "MCP_POSTGRES_PASSWORD is not set",
        ),
        (
            {
                "FEATURE_EXTERNAL_MCP": "true",
                "MCP_ACCESS_TOKEN": TOKEN,
                CLIENT_TOKEN_VARIABLE: TOKEN,
                "POSTGRES_USER": "eshop_app",
                "POSTGRES_PASSWORD": "shared-pw-placeholder",
                "MCP_POSTGRES_USER": "eshop_app",
                "MCP_POSTGRES_PASSWORD": "shared-pw-placeholder",
            },
            "dedicated role",
        ),
        (
            {
                "FEATURE_EXTERNAL_MCP": "true",
                "MCP_ACCESS_TOKEN": TOKEN,
                CLIENT_TOKEN_VARIABLE: TOKEN,
                "MCP_EXTERNAL_CALLS_PER_MINUTE": "0",
            },
            "mcp_external_calls_per_minute",
        ),
    ],
)
def test_real_process_refuses_to_start_without_printing_secrets(
    env: dict[str, str], message: str
) -> None:
    result = run_server(env)
    assert result.returncode == 2
    assert result.stdout == ""  # stdout carries the protocol and stays empty
    assert message in result.stderr
    for secret in (TOKEN, OTHER, "tooshort", "shared-pw-placeholder"):
        assert secret not in result.stderr
        assert secret not in result.stdout


def test_main_refuses_in_process_and_never_serves(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    async def never(_: object) -> None:
        raise AssertionError("must not serve")

    monkeypatch.setattr(runner, "serve", never)
    assert runner.main() == 2  # the feature flag is off by default
    captured = capsys.readouterr()
    assert "FEATURE_EXTERNAL_MCP" in captured.err
    assert captured.out == ""


def test_main_reports_invalid_settings_without_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    monkeypatch.setenv("MCP_EXTERNAL_CALLS_PER_MINUTE", "9999")
    monkeypatch.setenv("MCP_ACCESS_TOKEN", TOKEN)
    assert runner.main() == 2
    err = capsys.readouterr().err
    assert "mcp_external_calls_per_minute" in err
    assert "9999" not in err
    assert TOKEN not in err


def test_main_serves_when_every_check_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    served: list[Settings] = []

    async def fake_serve(settings: Settings) -> None:
        served.append(settings)

    monkeypatch.setattr(runner, "serve", fake_serve)
    monkeypatch.setenv("FEATURE_EXTERNAL_MCP", "true")
    monkeypatch.setenv("MCP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv(CLIENT_TOKEN_VARIABLE, TOKEN)
    monkeypatch.setenv("MCP_POSTGRES_PASSWORD", "unit-mcp-role-password-placeholder")
    assert runner.main() == 0
    assert len(served) == 1
    assert capsys.readouterr().out == ""


def test_non_ascii_client_token_is_compared_safely(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(LaunchRefusedError, match="does not match"):
        check_launch(settings_with(make_settings), {CLIENT_TOKEN_VARIABLE: "\ud800" + TOKEN})


def test_main_prints_only_the_exception_type_when_something_unexpected_happens(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    def boom() -> int:
        raise RuntimeError(f"connection failed for password {TOKEN}")

    monkeypatch.setattr(runner, "_main", boom)
    assert runner.main() == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "eshop-mcp stopped: RuntimeError"
    assert TOKEN not in captured.err + captured.out


@pytest.mark.parametrize(
    "attribute", ["rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls"]
)
def test_a_powerful_connected_role_is_refused(attribute: str) -> None:
    from app.mcp_server.launch import check_connected_role

    role = dict.fromkeys(
        ["rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls"], False
    )
    role[attribute] = True
    with pytest.raises(LaunchRefusedError, match=attribute):
        check_connected_role(role)


def test_an_unprivileged_connected_role_is_accepted() -> None:
    from app.mcp_server.launch import check_connected_role

    check_connected_role(
        dict.fromkeys(
            ["rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls"], False
        )
    )


def test_main_refuses_when_the_connected_role_is_powerful(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.mcp_server import runner

    async def refusing_serve(settings: Settings) -> None:
        raise LaunchRefusedError("MCP_POSTGRES_USER connects as a role with rolsuper")

    monkeypatch.setattr(runner, "serve", refusing_serve)
    monkeypatch.setenv("FEATURE_EXTERNAL_MCP", "true")
    monkeypatch.setenv("MCP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv(CLIENT_TOKEN_VARIABLE, TOKEN)
    monkeypatch.setenv("MCP_POSTGRES_PASSWORD", "unit-mcp-role-password-placeholder")
    assert runner.main() == runner.REFUSED_EXIT_CODE
    err = capsys.readouterr().err
    assert "rolsuper" in err
    assert TOKEN not in err
