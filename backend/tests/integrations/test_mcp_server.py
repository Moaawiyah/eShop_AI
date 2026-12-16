"""The MCP server built from a registry, exercised through the SDK's in-memory client."""

from __future__ import annotations

import json

import pytest
from mcp import Client

from app.integrations.mcp import Caller
from app.integrations.mcp.server import build_mcp_server
from tests.integrations.mcp_support import ASSISTANT, registry

pytestmark = pytest.mark.anyio


async def test_server_lists_only_permitted_tools_with_read_only_annotations() -> None:
    server = build_mcp_server(registry(), assistant=ASSISTANT, caller=Caller.anonymous())
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
    assert [t.name for t in tools] == ["echo_text"]
    tool = tools[0]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    assert tool.input_schema["additionalProperties"] is False
    assert tool.output_schema is not None


async def test_server_calls_a_tool_and_returns_structured_content() -> None:
    server = build_mcp_server(registry(), assistant=ASSISTANT, caller=Caller.anonymous())
    async with Client(server) as client:
        result = await client.call_tool("echo_text", {"text": "hi", "size": 2})
    assert not result.is_error
    assert result.structured_content == {"text": "hihi", "availability": "in_stock"}
    assert json.loads(result.content[0].text) == result.structured_content


@pytest.mark.parametrize(
    ("name", "arguments", "code"),
    [
        ("staff_echo", {"text": "x"}, "insufficient_scope"),
        ("hidden_echo", {"text": "x"}, "tool_not_allowed"),
        ("nope_tool", {}, "unknown_tool"),
        ("echo_text", {"text": "x", "role": "staff"}, "invalid_input"),
    ],
)
async def test_server_errors_are_safe_and_typed(name: str, arguments: dict, code: str) -> None:
    server = build_mcp_server(registry(), assistant=ASSISTANT, caller=Caller.anonymous())
    async with Client(server) as client:
        result = await client.call_tool(name, arguments)
    assert result.is_error
    message = result.content[0].text
    assert message.startswith(code)
    assert "Traceback" not in message
    assert "postgresql" not in message


async def test_server_enforces_a_session_call_cap() -> None:
    server = build_mcp_server(
        registry(), assistant=ASSISTANT, caller=Caller.anonymous(), calls_per_session=1
    )
    async with Client(server) as client:
        assert not (await client.call_tool("echo_text", {"text": "a"})).is_error
        second = await client.call_tool("echo_text", {"text": "b"})
    assert second.is_error
    assert second.content[0].text.startswith("tool_call_limit")
