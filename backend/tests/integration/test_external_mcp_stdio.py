"""The external MCP server as a real stdio subprocess against PostgreSQL (SHOP-073, ADR-0021).

The server is spawned exactly as an MCP client would, with its own minimal environment (the
SDK passes only a safe default set plus what we give it). No network port is involved.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.catalog.models import Product
from app.modules.inventory import InventoryService
from tests.integration.catalog_fixture import build_catalog
from tests.integration.conftest import REQUIRED
from tests.integration.test_ai_catalog_tools import (
    ACTIVE,
    SECRET_NUMBERS,
    STOCK,
    assert_no_stock,
)
from tests.log_leak_capture import capture_process_output

pytestmark = pytest.mark.anyio
BACKEND = Path(__file__).resolve().parents[2]
EXPECTED_TOOLS = {
    "search_products",
    "get_product",
    "compare_products",
    "list_categories",
    "get_availability",
}


@pytest.fixture(autouse=True)
def require_mcp_role(database_settings: Settings) -> None:
    if not database_settings.mcp_postgres_password.get_secret_value():
        if REQUIRED:
            pytest.fail("MCP_POSTGRES_PASSWORD is not set but database tests are required")
        pytest.skip("MCP_POSTGRES_PASSWORD not set (create the role: docs/mcp/README.md)")


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    """Committed data, so that the separate server process sees it."""
    await build_catalog(session)
    ids = dict(
        (
            await session.execute(
                Product.__table__.select().with_only_columns(Product.slug, Product.id)
            )
        ).all()
    )
    for slug, (on_hand, threshold) in STOCK.items():
        await InventoryService(session).set_stock(ids[slug], on_hand, threshold)
    await session.commit()


def server_env(settings: Settings, **extra: str) -> dict[str, str]:
    token = secrets.token_urlsafe(48)  # random per run: never a real credential
    return {
        "APP_ENV": "development",
        "FEATURE_EXTERNAL_MCP": "true",
        "MCP_ACCESS_TOKEN": token,
        "ESHOP_MCP_CLIENT_TOKEN": token,
        "POSTGRES_HOST": settings.postgres_host,
        "POSTGRES_PORT": str(settings.postgres_port),
        "POSTGRES_DB": settings.postgres_db,
        "POSTGRES_USER": settings.postgres_user,
        "POSTGRES_PASSWORD": settings.postgres_password.get_secret_value(),
        # The process connects with its own SELECT-only role (SHOP-082), not the application role.
        "MCP_POSTGRES_USER": settings.mcp_postgres_user,
        "MCP_POSTGRES_PASSWORD": settings.mcp_postgres_password.get_secret_value(),
        **extra,
    }


@asynccontextmanager
async def stdio_session(
    settings: Settings, log: Path, **extra: str
) -> AsyncIterator[ClientSession]:
    env = server_env(settings, **extra)
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "app.mcp_server"], env=env, cwd=BACKEND
    )
    try:
        with log.open("w") as errlog:
            async with (
                stdio_client(params, errlog=errlog) as (read, write),
                ClientSession(read, write) as client,
            ):
                await client.initialize()
                yield client
    finally:  # AC-036: the server's log is scanned, also when the test failed
        capture_process_output("mcp-server", log, env)


@pytest.fixture
def log_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as directory:
        yield Path(directory) / "server.log"


def log_text(log: Path) -> str:
    return log.read_text()


def logged_calls(log: Path) -> list[dict[str, Any]]:
    lines = [line for line in log_text(log).splitlines() if line.startswith("{")]
    return [e for e in map(json.loads, lines) if e["event"] == "mcp_tool_call"]


async def test_lists_exactly_the_five_public_tools_with_closed_schemas(
    catalog: None, database_settings: Settings, log_path: Path
) -> None:
    async with stdio_session(database_settings, log_path) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.input_schema["additionalProperties"] is False
        assert tool.output_schema is not None
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


async def test_valid_calls_return_active_products_and_categories_only(
    catalog: None, database_settings: Settings, log_path: Path
) -> None:
    async with stdio_session(database_settings, log_path) as client:
        found = await client.call_tool("search_products", {"page_size": 20})
        detail = await client.call_tool("get_product", {"slug": "vexel-strider"})
        availability = await client.call_tool("get_availability", {"slugs": ACTIVE})
        compare = await client.call_tool("compare_products", {"slugs": ACTIVE[:2]})
        categories = await client.call_tool("list_categories", {})
        inactive = [
            await client.call_tool("get_product", {"slug": slug})
            for slug in ("old-model", "draft-model", "no-such-product")
        ]
    assert not found.is_error
    assert found.structured_content is not None
    assert {i["slug"] for i in found.structured_content["items"]} == set(ACTIVE)
    assert detail.structured_content is not None
    assert detail.structured_content["price_cents"] == 150000
    assert {
        i["slug"]: i["availability"]
        for i in availability.structured_content["items"]  # type: ignore[index]
    } == {
        "vexel-strider": "in_stock",
        "lumora-aero": "low_stock",
        "vexel-buds": "out_of_stock",
        "lumora-pods": "out_of_stock",
    }
    for result in inactive:  # archived, draft and unknown look alike and say nothing more
        assert result.is_error
        assert result.content[0].text.startswith("product_not_found")  # type: ignore[union-attr]
    # AC-029: key and value scan of everything the client received (stock numbers exist in the DB).
    for result in (found, detail, availability, compare, categories):
        assert result.structured_content is not None
        assert_no_stock(result.structured_content)
        assert not any(n in json.dumps(result.structured_content) for n in SECRET_NUMBERS)
        assert not any(n in result.content[0].text for n in SECRET_NUMBERS)  # type: ignore[union-attr]
    assert "untrusted_text" in found.content[0].text  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("tool", "arguments", "code"),
    [
        ("search_products", {"page_size": 100000}, "invalid_input"),
        ("search_products", {"query": "x", "role": "admin"}, "invalid_input"),
        ("get_product", {"slug": "a; DROP TABLE products"}, "invalid_input"),
        ("compare_products", {"slugs": ["a"]}, "invalid_input"),
        ("create_order", {}, "unknown_tool"),
        ("run_sql", {"query": "select 1"}, "unknown_tool"),
        ("read_file", {"path": "/etc/passwd"}, "unknown_tool"),
        ("get_stock_levels", {}, "unknown_tool"),
    ],
)
async def test_invalid_input_and_forbidden_tools_are_denied_with_typed_errors(
    catalog: None,
    database_settings: Settings,
    log_path: Path,
    tool: str,
    arguments: dict[str, Any],
    code: str,
) -> None:
    async with stdio_session(database_settings, log_path) as client:
        result = await client.call_tool(tool, arguments)
    assert result.is_error
    message = result.content[0].text  # type: ignore[union-attr]
    assert message.startswith(code)
    assert "DROP TABLE" not in message
    assert "Traceback" not in message
    assert "postgresql" not in message


async def test_rate_limit_is_enforced_and_audit_records_hold_no_content(
    catalog: None, database_settings: Settings, log_path: Path
) -> None:
    async with stdio_session(
        database_settings, log_path, MCP_EXTERNAL_CALLS_PER_MINUTE="4"
    ) as client:
        results = [
            await client.call_tool("search_products", {"query": "strider-private-needle"}),
            await client.call_tool("get_product", {"slug": "vexel-strider"}),
            await client.call_tool("create_order", {}),
            await client.call_tool("list_categories", {}),
            await client.call_tool("list_categories", {}),
        ]
    assert [r.is_error for r in results] == [False, False, True, False, True]
    assert results[4].content[0].text.startswith("rate_limited")  # type: ignore[union-attr]
    calls = logged_calls(log_path)
    assert [(c["tool"], c["outcome"]) for c in calls] == [
        ("search_products", "ok"),
        ("get_product", "ok"),
        ("unknown", "denied_unknown_tool"),
        ("list_categories", "ok"),
        ("list_categories", "rate_limited"),
    ]
    assert all(c["caller_kind"] == "external_mcp" for c in calls)
    assert all(isinstance(c["latency_ms"], float) for c in calls)
    raw = log_text(log_path)
    for content in ("strider-private-needle", "vexel-strider", "150000", "create_order"):
        assert content not in raw  # no arguments, no results, no forged names
    assert SECRET_NUMBERS.isdisjoint(raw.split())


@pytest.mark.parametrize("level", ["INFO", "DEBUG"])
async def test_a_denial_is_logged_to_stderr_as_a_content_free_event(
    catalog: None, database_settings: Settings, log_path: Path, level: str
) -> None:
    canaries = ("canary-tool-7f3a", "canary-argument-91bd", "canary-key-44c0")
    async with stdio_session(database_settings, log_path, LOG_LEVEL=level) as client:
        for _attempt in range(2):
            result = await client.call_tool(canaries[0], {canaries[2]: canaries[1]})
            assert result.is_error
        assert (await client.call_tool("get_product", {"slug": canaries[1]})).is_error
    raw = log_text(log_path)
    assert not [canary for canary in canaries if canary in raw]
    entries = [json.loads(line) for line in raw.splitlines() if line.startswith("{")]
    events = [e for e in entries if e["event"] == "ai_tool_denied"]
    assert [(e["tool"], e["reason"], e["caller_kind"]) for e in events] == [
        ("unknown", "unknown_tool", "external_mcp")
    ] * 2
    assert len({e["event_id"] for e in events}) == 2
    assert len({e["correlation_id"] for e in events} - {None}) == 2  # one per tool call
    assert set(events[0]) == {
        "timestamp",
        "level",
        "service",
        "logger",
        "event",
        "correlation_id",
        "security_event",
        "event_id",
        "assistant",
        "tool",
        "reason",
        "caller_kind",
    }


async def test_a_malformed_tool_call_leaves_no_client_text_on_stderr(
    catalog: None, database_settings: Settings, log_path: Path
) -> None:
    """A raw client that sends what the SDK client would not: nothing typed may be logged."""
    initialize = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "raw", "version": "1"},
    }
    messages: list[dict[str, Any]] = [
        {"id": 1, "method": "initialize", "params": initialize},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": ["canary-name-list"]}},
        {"id": 3, "method": "tools/call", "params": {"name": "x", "arguments": "canary-text"}},
        {"id": 4, "method": "canary/method", "params": {"x": "canary-params"}},
    ]
    lines = [json.dumps({"jsonrpc": "2.0", **message}) for message in messages]
    lines.append("canary-not-json {")
    with log_path.open("w") as errlog:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "app.mcp_server",
            env=server_env(database_settings, LOG_LEVEL="DEBUG"),
            cwd=BACKEND,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=errlog,
        )
        assert process.stdin is not None
        assert process.stdout is not None
        process.stdin.write(("\n".join(lines) + "\n").encode())
        for _answer in range(4):  # initialize and the three calls with an ID
            assert await asyncio.wait_for(process.stdout.readline(), timeout=20)
        process.stdin.close()
        await asyncio.wait_for(process.wait(), timeout=20)
    raw = log_text(log_path)
    assert "External MCP server ready" in raw
    assert "canary" not in raw


async def test_in_process_server_audits_without_content_and_shares_one_audit_log(
    catalog: None, database_settings: Settings
) -> None:
    """The composition root without a subprocess: same wiring, records inspectable."""
    from mcp import Client

    from app.database.engine import Database
    from app.integrations.mcp import CallerKind, Outcome, ToolAuditLog
    from app.mcp_server.runner import external_server

    audit = ToolAuditLog()
    database = Database(database_settings)
    try:
        async with (
            external_server(database_settings, database, audit) as server,
            Client(server) as client,
        ):
            tools = (await client.list_tools()).tools
            ok = await client.call_tool("get_product", {"slug": "vexel-strider"})
            bad = await client.call_tool("get_product", {"slug": "BAD SLUG"})
            forged = await client.call_tool("shell_exec", {"cmd": "id"})
    finally:
        await database.dispose()
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert not ok.is_error
    assert bad.is_error
    assert forged.is_error
    assert [r.outcome for r in audit.records] == [
        Outcome.OK,
        Outcome.INVALID_INPUT,
        Outcome.DENIED_UNKNOWN,
    ]
    assert {r.caller_kind for r in audit.records} == {CallerKind.EXTERNAL_MCP}
    assert [r.tool for r in audit.records] == ["get_product", "get_product", "unknown"]
    assert {r.assistant for r in audit.records} == {"external_mcp"}
    assert len(audit.denied) == 1
    assert "vexel-strider" not in repr(audit.records)


async def test_serve_wires_the_server_to_stdio_and_releases_the_database(
    catalog: None, database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.mcp_server import runner

    seen: list[Any] = []

    async def fake_stdio(server: Any) -> None:
        seen.append(server)

    monkeypatch.setattr(runner, "serve_stdio", fake_stdio)
    await runner.serve(database_settings)
    assert len(seen) == 1


async def test_mcp_database_sessions_are_read_only_and_the_app_database_is_not(
    catalog: None, database_settings: Settings
) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.database.engine import Database

    read_only, normal = Database(database_settings, read_only=True), Database(database_settings)
    try:
        async with read_only.session() as session:
            assert (await session.execute(text("SELECT 1"))).scalar_one() == 1
            with pytest.raises(DBAPIError, match="read-only"):
                await session.execute(text("UPDATE products SET name = 'x'"))
        async with normal.session() as session:
            await session.execute(text("UPDATE products SET name = name WHERE false"))
            await session.rollback()
    finally:
        await read_only.dispose()
        await normal.dispose()
