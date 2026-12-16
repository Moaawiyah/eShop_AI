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
from app.modules.inventory import InventoryService

SHOPPING_ASSISTANT = "shopping_assistant"


def build_tool_registry(session: AsyncSession, audit: ToolAuditLog | None = None) -> ToolRegistry:
    """A registry with the five public catalog tools, allow-listed for the shopping assistant.
    `audit` is the application-wide log (`app.state.tool_audit`) so tests see every call."""
    registry = ToolRegistry(audit)
    register_catalog_tools(
        registry, CatalogService(session), InventoryService(session), ProductListing(session)
    )
    registry.allow(SHOPPING_ASSISTANT, CATALOG_TOOL_NAMES)
    return registry
