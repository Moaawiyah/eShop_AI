"""The graph's deterministic access to catalog data: registry calls with a per-turn cap.

Every call goes through `ToolRegistry.call` (allow-list, scope, schema validation, output
bounds, audit) with a `TurnCounter`. The model never chooses a tool or its arguments; the
graph does. Retries use the same counter, so they cannot bypass the cap (ADR-0022 decision 4).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from app.integrations.mcp import (
    Caller,
    ToolCallLimitError,
    ToolDeniedError,
    ToolError,
    ToolRegistry,
    TurnCounter,
)
from app.modules.ai.bootstrap import SHOPPING_ASSISTANT
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.name_parts import CatalogName
from app.modules.ai.requirements import AttributeInfo
from app.modules.ai.tools.schemas import (
    AttributeFilterInput,
    CompareProductsOutput,
    ListCategoriesOutput,
    ProductDetailOutput,
    SearchProductsOutput,
)


class CatalogReference(Protocol):
    """Read-only catalog reference data: a category's attributes and, for genuine products, the
    names that a question is compared with. Facts about a product come from the tools only."""

    async def attribute_keys(self, category_slug: str) -> frozenset[str]: ...

    async def attributes(self, category_slug: str) -> Sequence[AttributeInfo]: ...

    async def product_names(self) -> Sequence[CatalogName]: ...


class ToolGateway:
    def __init__(self, registry: ToolRegistry, caller: Caller, turn: TurnCounter) -> None:
        self._registry, self._caller, self._turn = registry, caller, turn

    @property
    def calls(self) -> int:
        return self._turn.used

    @property
    def remaining(self) -> int:
        """Tool calls the turn may still make (the cap is shared by the graph and the fallback)."""
        return self._turn.limit - self._turn.used

    async def _call(self, name: str, arguments: dict[str, Any]) -> Any:
        try:
            return (
                await self._registry.call(
                    SHOPPING_ASSISTANT, self._caller, name, arguments, turn=self._turn
                )
            ).output
        except ToolCallLimitError:
            raise AssistantDegraded("budget_exhausted", "tool_call_limit") from None
        except ToolDeniedError:
            raise AssistantDegraded("provider_unavailable", "tool_denied") from None

    async def categories(self) -> ListCategoriesOutput:
        out: ListCategoriesOutput = await self._call("list_categories", {})
        return out

    async def search(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        brands: list[str] | None = None,
        price_min_cents: int | None = None,
        price_max_cents: int | None = None,
        availability: list[str] | None = None,
        attributes: list[AttributeFilterInput] | None = None,
        sort: str | None = None,
        page_size: int = 20,
    ) -> SearchProductsOutput:
        arguments: dict[str, Any] = {"page_size": page_size}
        optional = {
            "query": query,
            "category": category,
            "brands": brands or None,
            "price_min_cents": price_min_cents,
            "price_max_cents": price_max_cents,
            "availability": availability or None,
            "attributes": [a.model_dump(exclude_none=True) for a in attributes or []] or None,
            "sort": sort,
        }
        arguments.update({k: v for k, v in optional.items() if v is not None})
        out: SearchProductsOutput = await self._call("search_products", arguments)
        return out

    async def specs(self, slugs: list[str]) -> dict[str, dict[str, bool | float | str]]:
        """Specification values by product slug and attribute key (up to four products per
        call, through the comparison tool); empty when the catalog cannot answer."""
        if len(slugs) == 1:  # a comparison needs two products: read the one product instead
            try:
                detail: ProductDetailOutput = await self._call("get_product", {"slug": slugs[0]})
            except ToolError:
                return {}
            return {slugs[0]: {s.key: s.value for s in detail.specifications}}
        result = await self.compare(slugs)
        if result is None:
            return {}
        table: dict[str, dict[str, bool | float | str]] = {p.slug: {} for p in result.products}
        for row in result.rows:
            for product, cell in zip(result.products, row.cells, strict=False):
                if cell is not None:
                    table[product.slug][row.key] = cell.value
        return table

    async def product(self, slug: str) -> ProductDetailOutput:
        out: ProductDetailOutput = await self._call("get_product", {"slug": slug})
        return out

    async def compare(self, slugs: list[str]) -> CompareProductsOutput | None:
        """None when a slug is unknown or inactive (a safe, expected tool failure)."""
        try:
            out: CompareProductsOutput = await self._call("compare_products", {"slugs": slugs})
        except ToolError:
            return None
        return out
