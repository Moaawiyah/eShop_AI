"""AI module composition (SHOP-066: tool registry only; SHOP-067 extends it).

Not wired into the application router or bootstrap yet. Services are bound to one database
session, so build a registry per request or per turn.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.mcp import ToolAuditLog, ToolRegistry
from app.modules.ai.tools import CATALOG_TOOL_NAMES, register_catalog_tools
from app.modules.catalog import CatalogService
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.inventory import InventoryService

SHOPPING_ASSISTANT = "shopping_assistant"
EXTERNAL_MCP_ASSISTANT = "external_mcp"  # the local stdio MCP server (SHOP-073)


def build_tool_registry(
    session: AsyncSession,
    audit: ToolAuditLog | None = None,
    assistant: str = SHOPPING_ASSISTANT,
    *,
    profile: CatalogProfile = SYNTHETIC_PROFILE,
) -> ToolRegistry:
    """A registry with the five public catalog tools, allow-listed for `assistant` (the shopping
    assistant, or `EXTERNAL_MCP_ASSISTANT` for the stdio server: the same five, nothing else).
    `audit` is the application-wide log (`app.state.tool_audit`) so tests see every call."""
    registry = ToolRegistry(audit)
    register_catalog_tools(
        registry,
        CatalogService(session),
        InventoryService(session),
        ProductListing(session, profile=profile),
    )
    registry.allow(assistant, CATALOG_TOOL_NAMES)
    return registry
