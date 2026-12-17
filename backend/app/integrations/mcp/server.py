"""MCP server built from a registry with the official `mcp` SDK (ADR-0021 decision 3).

The only module that imports the SDK. The caller and assistant are fixed when the server is
built (by the application, never by the client), so every `tools/call` is authorized by the
registry exactly as an in-process call. Errors reach the client as safe messages only.
Transport (stdio, SHOP-073) is not part of this module.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from mcp import types
from mcp.server import Server, ServerRequestContext

from app.integrations.mcp.caller import Caller
from app.integrations.mcp.errors import ToolError
from app.integrations.mcp.registry import CallBudget, ToolRegistry, TurnCounter

McpServer = Server[Any]  # for callers outside this package (the SDK stays confined here)


def build_mcp_server(
    registry: ToolRegistry,
    *,
    assistant: str,
    caller: Caller,
    name: str = "eshop-catalog",
    calls_per_session: int | None = None,
    call_budget: CallBudget | None = None,
    call_scope: Callable[[], AbstractAsyncContextManager[ToolRegistry]] | None = None,
    max_concurrent_calls: int | None = None,
) -> McpServer:
    """`calls_per_session` caps the total calls the server accepts (hard stop, then errors).
    `call_budget` is any other per-attempt limit (the external rate limiter, SHOP-073).
    `call_scope` yields the registry for one call, for registries bound to a per-call database
    session; `registry` then only describes the tools and must share the audit log.
    `max_concurrent_calls` bounds calls in flight (the rest wait)."""
    gate = asyncio.Semaphore(max_concurrent_calls) if max_concurrent_calls else None
    turn = call_budget or (TurnCounter(calls_per_session) if calls_per_session else None)

    async def list_tools(
        ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        tools = []
        for spec in registry.list_tools(assistant, caller):
            input_schema, output_schema = spec.json_schemas()
            tools.append(
                types.Tool(
                    name=spec.name,
                    description=spec.description,
                    input_schema=input_schema,
                    output_schema=output_schema,
                    annotations=types.ToolAnnotations(
                        read_only_hint=True, destructive_hint=False, open_world_hint=False
                    ),
                )
            )
        return types.ListToolsResult(tools=tools)

    async def run_call(params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            if call_scope is None:
                result = await registry.call(
                    assistant, caller, params.name, params.arguments or {}, turn=turn
                )
            else:
                async with call_scope() as scoped:
                    result = await scoped.call(
                        assistant, caller, params.name, params.arguments or {}, turn=turn
                    )
        except ToolError as error:
            message = f"{error.code}: {error.public_message}"
            return types.CallToolResult(content=[types.TextContent(text=message)], is_error=True)
        except Exception:  # never let an unexpected failure (for example a session) escape
            message = "tool_failed: The tool could not complete the request."
            return types.CallToolResult(content=[types.TextContent(text=message)], is_error=True)
        return types.CallToolResult(
            content=[types.TextContent(text=json.dumps(result.data, separators=(",", ":")))],
            structured_content=result.data,
        )

    async def call_tool(
        ctx: ServerRequestContext[Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        if gate is None:
            return await run_call(params)
        async with gate:
            return await run_call(params)

    return Server(name, on_list_tools=list_tools, on_call_tool=call_tool)
