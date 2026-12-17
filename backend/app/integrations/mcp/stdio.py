"""Serve an MCP server over the process's stdin and stdout (SHOP-073, ADR-0021).

stdio is the only transport: the operating-system process boundary is the security boundary
and no network port is opened. Imports the SDK, so it lives in this package.
"""

from __future__ import annotations

from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server


async def serve_stdio(server: Server[Any]) -> None:
    """Run until the client closes stdin."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
