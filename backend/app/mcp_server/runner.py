"""Composition root of the stdio MCP server: settings, database, registry, rate limit, serve.

The same `ToolRegistry` and five tools as the shopping assistant, under the `external_mcp`
allow-list and an `external_mcp` caller. Each call gets its own database session (the registry
services are session-bound); the audit log and the rate limiter are shared across calls.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic import ValidationError
from sqlalchemy import text

import app.model_registry  # noqa: F401  (every table must be known to the mapper)
from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.core.tracing_guard import tracing_problems
from app.database.engine import Database
from app.database.urls import mcp_url
from app.integrations.mcp import Caller, CallRateLimiter, ToolAuditLog, ToolRegistry
from app.integrations.mcp.server import McpServer, build_mcp_server
from app.integrations.mcp.stdio import serve_stdio
from app.mcp_server.launch import LaunchRefusedError, check_connected_role, check_launch
from app.modules.ai.bootstrap import EXTERNAL_MCP_ASSISTANT, build_tool_registry
from app.modules.catalog.profile import catalog_profile

logger = logging.getLogger(__name__)
REFUSED_EXIT_CODE = 2
CRASHED_EXIT_CODE = 1
MAX_CONCURRENT_CALLS = 4


@asynccontextmanager
async def external_server(
    settings: Settings, database: Database, audit: ToolAuditLog
) -> AsyncIterator[McpServer]:
    """The MCP server for one external client; also used in-memory by the tests."""

    profile = catalog_profile(settings.catalog_profile)

    @asynccontextmanager
    async def call_scope() -> AsyncIterator[ToolRegistry]:
        async with database.session() as session:
            yield build_tool_registry(session, audit, EXTERNAL_MCP_ASSISTANT, profile=profile)

    listing_session = database.session()  # never queried: only describes the tools
    try:
        yield build_mcp_server(
            build_tool_registry(listing_session, audit, EXTERNAL_MCP_ASSISTANT, profile=profile),
            assistant=EXTERNAL_MCP_ASSISTANT,
            caller=Caller.external_mcp(),
            call_budget=CallRateLimiter(settings.mcp_external_calls_per_minute),
            call_scope=call_scope,
            max_concurrent_calls=MAX_CONCURRENT_CALLS,
        )
    finally:
        await listing_session.close()


CONNECTED_ROLE_QUERY = text(
    "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls "
    "FROM pg_roles WHERE rolname = current_user"
)


async def verify_connected_role(database: Database) -> None:
    """Refuses to serve unless the role actually connected is unprivileged (Low 1, PR #126)."""
    async with database.session() as session:
        role = (await session.execute(CONNECTED_ROLE_QUERY)).mappings().one()
    check_connected_role(dict(role))


async def serve(settings: Settings) -> None:
    database = Database(settings, mcp_url(settings), read_only=True)  # SELECT-only role
    try:
        await verify_connected_role(database)
        async with external_server(settings, database, ToolAuditLog()) as server:
            logger.info("External MCP server ready (stdio)")
            await serve_stdio(server)
    finally:
        await database.dispose()


def refuse(reason: str) -> int:
    print(f"eshop-mcp refused to start: {reason}", file=sys.stderr)  # noqa: T201
    return REFUSED_EXIT_CODE


def main() -> int:
    """Never lets an exception message (which could hold a value) reach the terminal."""
    try:
        return _main()
    except Exception as error:
        print(f"eshop-mcp stopped: {type(error).__name__}", file=sys.stderr)  # noqa: T201
        return CRASHED_EXIT_CODE


def _main() -> int:
    traced = tracing_problems()
    if traced:  # names only; the Settings guard repeats this check for every other entry point
        return refuse("LangSmith/LangChain tracing must stay disabled; unset " + ", ".join(traced))
    try:
        settings = get_settings()
    except ValidationError as error:  # locations and rule names only: values may be secrets
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in error.errors())
        return refuse(f"invalid settings: {fields}")
    try:
        check_launch(settings, os.environ)
    except LaunchRefusedError as error:
        return refuse(str(error))
    configure_logging(settings.log_level, settings.log_format, "eshop-mcp", stream=sys.stderr)
    try:
        asyncio.run(serve(settings))
    except LaunchRefusedError as error:
        return refuse(str(error))
    return 0
