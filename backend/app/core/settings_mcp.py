"""External MCP access settings (ADR-0021, SHOP-073). Local stdio only, off by default.

The access token is never part of the HTTP application's behaviour: only the separate stdio
process (`python -m app.mcp_server`) reads it. Messages name the setting, never a value.
"""

from __future__ import annotations

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings

MCP_TOKEN_MIN_LENGTH = 32


class McpSettings(BaseSettings):
    feature_external_mcp: bool = False
    mcp_access_token: SecretStr = SecretStr("")
    mcp_external_calls_per_minute: int = Field(default=60, ge=1, le=600)
    # Dedicated SELECT-only database role of the stdio process (SHOP-082). The password has no
    # default: the server refuses to start without it, or when it reuses another role.
    mcp_postgres_user: str = Field(default="eshop_mcp_reader", pattern=r"^[a-z][a-z0-9_]{0,62}$")
    mcp_postgres_password: SecretStr = SecretStr("")
