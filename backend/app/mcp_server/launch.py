"""Start-up checks for the external MCP server (ADR-0021 decision 4).

Every refusal names the missing or wrong setting and never a value, so a token cannot reach
a terminal, a client log or a stack trace.
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping

from app.core.settings import Settings
from app.core.settings_mcp import MCP_TOKEN_MIN_LENGTH

CLIENT_TOKEN_VARIABLE = "ESHOP_MCP_CLIENT_TOKEN"  # noqa: S105 (a variable name, not a secret)
MIN_DISTINCT_CHARACTERS = 16  # rejects "aaaa..." and other trivially repetitive tokens
# Role attributes that would let the connected role undo the read-only setting or escalate.
POWERFUL_ROLE_ATTRIBUTES = (
    "rolsuper",
    "rolcreaterole",
    "rolcreatedb",
    "rolreplication",
    "rolbypassrls",
)


class LaunchRefusedError(Exception):
    """The server must not start; the message is safe to print."""


def check_launch(settings: Settings, environ: Mapping[str, str]) -> None:
    if not settings.feature_external_mcp:
        raise LaunchRefusedError("FEATURE_EXTERNAL_MCP is not true (external MCP is disabled).")
    if settings.app_env != "development":
        raise LaunchRefusedError("APP_ENV must be development (local use only).")
    expected = settings.mcp_access_token.get_secret_value()
    if not expected:
        raise LaunchRefusedError("MCP_ACCESS_TOKEN is not set.")
    if len(expected) < MCP_TOKEN_MIN_LENGTH:
        raise LaunchRefusedError(
            f"MCP_ACCESS_TOKEN must be at least {MCP_TOKEN_MIN_LENGTH} characters."
        )
    if len(set(expected)) < MIN_DISTINCT_CHARACTERS:
        raise LaunchRefusedError(
            f"MCP_ACCESS_TOKEN must contain at least {MIN_DISTINCT_CHARACTERS} distinct characters."
        )
    supplied = environ.get(CLIENT_TOKEN_VARIABLE, "")
    if not supplied:
        raise LaunchRefusedError(f"{CLIENT_TOKEN_VARIABLE} is not set in the client environment.")
    if not hmac.compare_digest(
        supplied.encode(errors="replace"), expected.encode(errors="replace")
    ):
        raise LaunchRefusedError(f"{CLIENT_TOKEN_VARIABLE} does not match MCP_ACCESS_TOKEN.")
    check_database_role(settings)


def check_database_role(settings: Settings) -> None:
    """The process needs its own SELECT-only role, never the application or migration role."""
    user = settings.mcp_postgres_user
    password = settings.mcp_postgres_password.get_secret_value()
    if not password:
        raise LaunchRefusedError("MCP_POSTGRES_PASSWORD is not set (the MCP database role).")
    if user in {settings.postgres_user, settings.postgres_migration_user}:
        raise LaunchRefusedError(
            "MCP_POSTGRES_USER must be a dedicated role, not POSTGRES_USER or "
            "POSTGRES_MIGRATION_USER."
        )
    reused = {
        settings.postgres_password.get_secret_value(),
        settings.postgres_migration_password.get_secret_value(),
    }
    if password in reused:
        raise LaunchRefusedError(
            "MCP_POSTGRES_PASSWORD must differ from the application and migration passwords."
        )


def powerful_attributes(role: Mapping[str, object]) -> list[str]:
    """The attributes of the connected role (a `pg_roles` row) that a SELECT-only role must lack."""
    return [name for name in POWERFUL_ROLE_ATTRIBUTES if role.get(name)]


def check_connected_role(role: Mapping[str, object]) -> None:
    """Checked at run time against the real role: the name and password checks above cannot tell
    whether MCP_POSTGRES_USER names a superuser or another powerful role."""
    found = powerful_attributes(role)
    if found:
        raise LaunchRefusedError(
            "MCP_POSTGRES_USER connects as a role with "
            + ", ".join(found)
            + "; it must be the dedicated SELECT-only role."
        )
