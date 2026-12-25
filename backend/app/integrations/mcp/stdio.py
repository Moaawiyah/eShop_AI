"""Serve an MCP server over the process's stdin and stdout (SHOP-073, ADR-0021).

stdio is the only transport: the operating-system process boundary is the security boundary
and no network port is opened. Imports the SDK, so it lives in this package.
"""

from __future__ import annotations

import logging
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server


def _content_free(record: logging.LogRecord) -> bool:
    """The SDK's own messages quote what a client sent (a method, a malformed line): keep the
    logger and level, drop the text (NFR-SEC-019, NFR-AI-004)."""
    if record.name == "mcp" or record.name.startswith("mcp."):
        record.msg, record.args = "mcp_sdk_message", ()
    return True


async def serve_stdio(server: Server[Any]) -> None:
    """Run until the client closes stdin."""
    for handler in logging.getLogger().handlers:
        handler.addFilter(_content_free)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
