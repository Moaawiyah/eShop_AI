"""Changes what the product search tool returns, to reveal what the assistant does with it.

`search_timeout`: the search runs into its time limit.

`only_violating`: the luck probe. A dropped requirement is invisible when every product shown
happens to meet it. So the question is asked again while the search returns only those of its own
results that violate ONE requirement. A requirement applied in the search arguments leaves nothing
to return, and one applied later in code removes them; only a dropped one gets them on screen.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from app.integrations.mcp.errors import ToolTimeoutError
from app.integrations.mcp.registry import ToolRegistry, ToolResult

SEARCH = "search_products"
PAGE_SIZE, MAX_PAGES = 20, 50  # the limits of the tool's input schema
Next = Callable[[dict[str, Any]], Awaitable[ToolResult]]


@contextmanager
def _search_replaced(search: Callable[[Next, dict[str, Any]], Awaitable[Any]]) -> Iterator[None]:
    original = ToolRegistry._run

    async def run(self: ToolRegistry, spec: Any, arguments: Any) -> Any:
        if spec.name != SEARCH:
            return await original(self, spec, arguments)
        return await search(lambda args: original(self, spec, args), dict(arguments))

    with patch.object(ToolRegistry, "_run", run):
        yield


@contextmanager
def search_timeout() -> Iterator[None]:
    async def fail(call: Next, arguments: dict[str, Any]) -> Any:
        raise ToolTimeoutError

    with _search_replaced(fail):
        yield


@contextmanager
def only_violating(violators: set[str]) -> Iterator[list[dict[str, Any]]]:
    """Yields the arguments of the replaced searches. None made, but products shown: the assistant
    has another way to search and the probe proves nothing."""
    calls: list[dict[str, Any]] = []

    async def search(call: Next, arguments: dict[str, Any]) -> ToolResult:
        calls.append(arguments)
        first = await call(arguments)  # the assistant's own call, with its own errors
        items: list[Any] = []
        for page in range(1, MAX_PAGES + 1):
            output: Any = (await call({**arguments, "page": page, "page_size": PAGE_SIZE})).output
            items += [item for item in output.items if item.slug in violators]
            if page >= output.total_pages:
                break
        size = first.output.page_size  # type: ignore[attr-defined]
        update = {"items": items[:size], "page": 1, "total_items": len(items), "total_pages": -(-len(items) // size)}  # fmt: skip
        changed = first.output.model_copy(update=update)
        return ToolResult(first.tool, changed, changed.model_dump(mode="json"))

    with _search_replaced(search):
        yield calls
