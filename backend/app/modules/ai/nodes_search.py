"""Graph nodes for recommendations: search (tools) and rank (code)."""

from __future__ import annotations

import re

from app.integrations.mcp import ToolError, ToolFailedError
from app.modules.ai import resolve
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.ranking import RankPrefs, rank
from app.modules.ai.tools.schemas import AttributeFilterInput
from app.modules.ai.turn import TurnDeps, TurnState

MAX_QUERY_WORDS = 4
GENERIC_FAILURE = "tool_failed"  # the registry's code for an unexpected handler error
WORDS = re.compile(r"[a-z][a-z0-9-]{2,}")


def query_words(state: TurnState) -> list[str]:
    intent = state.get("intent")
    words = list(intent.keywords) if intent else []
    words += WORDS.findall(state["text"].lower())
    return list(dict.fromkeys(w for w in words if w not in resolve.FILLER))[:MAX_QUERY_WORDS]


async def usable_attributes(
    deps: TurnDeps, category: str | None, wanted: list[AttributeConstraint]
) -> tuple[list[AttributeConstraint], bool]:
    """Filters whose key exists for the category (the rest are dropped); True if any dropped."""
    if not wanted:
        return [], False
    keys = await deps.reference.attribute_keys(category) if category else frozenset()
    kept = [a for a in wanted if a.key in keys]
    return kept, len(kept) != len(wanted)


async def search(state: TurnState, deps: TurnDeps) -> TurnState:
    """Live catalog search through the registry; filters are validated first."""
    listing = await deps.tools.categories()
    categories = [(c.slug, c.name) for c in listing.categories]
    slugs = {slug for slug, _ in categories}
    category = state.get("category")
    if category not in slugs:
        category = resolve.infer_category(state["text"], categories)
    attributes, dropped = await usable_attributes(deps, category, state.get("attributes", []))
    notices = list(state.get("notices", []))
    if dropped:
        notices.append("I ignored a requirement that does not apply to this kind of product.")
    query = None if category else " ".join(query_words(state)) or None
    candidates = {}
    if category or query:
        try:
            result = await deps.tools.search(
                query=query,
                category=category,
                brands=state.get("brands"),
                price_max_cents=state.get("budget_cents"),
                availability=["in_stock", "low_stock"],
                attributes=[
                    AttributeFilterInput.model_validate(a.model_dump()) for a in attributes
                ],
                sort=None
                if query
                else ("price_asc" if state.get("prefer_low_price") else "rating"),
            )
        except ToolFailedError as error:
            if error.code == GENERIC_FAILURE:
                raise AssistantDegraded("provider_unavailable", "catalog_unavailable") from None
            result = None
        except ToolError:
            result = None
        candidates = {card.slug: card for card in result.items} if result else {}
    return {
        "categories": categories,
        "category": category,
        "attributes": attributes,
        "candidates": candidates,
        "notices": notices,
    }


async def rank_candidates(state: TurnState, deps: TurnDeps) -> TurnState:
    prefs = RankPrefs(
        budget_cents=state.get("budget_cents"),
        brands=frozenset(state.get("brands", [])),
        exclude_slugs=frozenset(state.get("exclude", [])),
        prefer_low_price=state.get("prefer_low_price", False),
    )
    return {"shown": rank(list(state.get("candidates", {}).values()), prefs)}
