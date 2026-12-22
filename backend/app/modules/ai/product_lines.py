"""Searches for a product line ("the cheapest iPhone") and what a search applied (SHOP-128).

`realworld` only: used by the `search` node in `nodes_search.py`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.integrations.mcp import ToolError
from app.modules.ai import resolve, templates
from app.modules.ai.name_parts import OTHER_TYPES, VARIANTS
from app.modules.ai.tools.schemas import ProductCard
from app.modules.ai.turn import TurnDeps, TurnState

LINE_PAGE = 20
MAX_TEXT = 500


def within(slug: str, ancestor: str | None, parents: Mapping[str, str | None]) -> bool:
    current: str | None = slug
    for _ in range(5):  # deeper than any category path
        if current is None:
            return False
        if current == ancestor:
            return True
        current = parents.get(current)
    return False


def wish_for_line(text: str, line: tuple[str, list[str]]) -> str | None:
    """ "A mouse for my MacBook": the wish is "a mouse". None when the line itself is wanted."""
    before = re.search(
        rf"([^,.;!?]*)\b(?:for|with|to|fits?|on)\s+(?:(?:my|the|an?|our)\s+)?{re.escape(line[0])}",
        text[:MAX_TEXT],
        re.IGNORECASE,
    )
    if before is None or OTHER_TYPES.isdisjoint(re.findall(r"\w+", before[1].lower())):
        return None
    return before[1].strip()


def asks_for_line(
    text: str, line: tuple[str, list[str]], categories: list[tuple[str, str]]
) -> bool:
    """ "Which iPhone has the best display?" asks for iPhones, "an iPhone charger" does not."""
    match = re.search(rf"\b{re.escape(line[0])}s?\b", text, re.IGNORECASE)
    if match is None:
        return False
    after = re.findall(r"\w+", text[match.end() :].lower())
    # The rest of a model name comes first: "iPhone 15 Pro charger".
    kind = next((w for w in after if w not in VARIANTS and not any(c.isdigit() for c in w)), "")
    if kind in OTHER_TYPES:
        return False
    return resolve.infer_category(text[: match.start()], categories) is None


async def line_cards(
    state: TurnState, deps: TurnDeps, line: tuple[str, list[str]]
) -> list[ProductCard]:
    """In-stock products of a line within the price limits ("iPhones under $500")."""
    try:
        result = await deps.tools.search(
            query=line[0],
            price_min_cents=state.get("price_min_cents"),
            price_max_cents=state.get("budget_cents"),
            availability=["in_stock", "low_stock"],
            sort="price_asc" if state.get("prefer_low_price") else "price_desc",
            page_size=LINE_PAGE,
        )
    except ToolError:
        return []
    return [card for card in result.items if card.slug in line[1]]


def applied_limits(state: TurnState, subject: str | None, attributes: list[str]) -> list[str]:
    """The limits of this search in fixed and catalog words."""
    low, high = state.get("price_min_cents"), state.get("budget_cents")
    applied = [subject] if subject else []
    if low is not None:
        applied.append(f"from {templates.dollars(low)}")
    if high is not None:
        applied.append(f"up to {templates.dollars(high)}")
    known = state.get("brand_names", {})
    if brands := [known[b] for b in state.get("brands", []) if b in known]:
        applied.append("brand " + " or ".join(brands))
    if excluded := [known[b] for b in state.get("exclude_brands", []) if b in known]:
        applied.append("not " + ", ".join(excluded))
    if state.get("ruled_out"):
        applied.append("without the products you ruled out")
    applied += [name if name[:2].isupper() else name[:1].lower() + name[1:] for name in attributes]
    if state.get("prefer_low_price"):
        applied.append("lowest price first")
    elif state.get("highest_price"):
        applied.append("highest price first")
    return applied
