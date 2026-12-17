"""Graph nodes for recommendations: search (tools) and rank (code)."""

from __future__ import annotations

import re

from app.integrations.mcp import ToolError, ToolFailedError
from app.modules.ai import requirements, resolve
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.ranking import RankPrefs, rank
from app.modules.ai.tools.schemas import AttributeFilterInput, ProductCard
from app.modules.ai.turn import TurnDeps, TurnState

MAX_QUERY_WORDS = 4
GENERIC_FAILURE = "tool_failed"  # the registry's code for an unexpected handler error
WORDS = re.compile(r"[a-z][a-z0-9-]{2,}")


def query_words(state: TurnState) -> list[str]:
    intent = state.get("intent")
    words = list(intent.keywords) if intent else []
    words += WORDS.findall(state["text"].lower())
    return list(dict.fromkeys(w for w in words if w not in resolve.FILLER))[:MAX_QUERY_WORDS]


TRUSTED_LABELS = {"ram_gb": "RAM", "storage_gb": "storage"}


async def usable_attributes(
    deps: TurnDeps, category: str | None, state: TurnState
) -> requirements.Resolved:
    """Attribute filters to apply for the category, and the requirements that could not be."""
    schema = await deps.reference.attributes(category) if category else []
    return requirements.resolve(
        state["text"],
        schema,
        trusted=state.get("attributes", []),
        proposed=state.get("proposed_attributes", []),
        trusted_labels=TRUSTED_LABELS,
    )


MAX_SPEC_CHECKS = 12  # candidates whose specs are read (at most three comparison calls)
SPEC_CHUNK = 4


async def apply_post_filters(
    deps: TurnDeps,
    candidates: dict[str, ProductCard],
    state: TurnState,
    filters: list[AttributeConstraint],
) -> dict[str, ProductCard]:
    """Keep the candidates whose spec values satisfy filters the catalog cannot apply itself.
    Only the best-ranked candidates are checked (the tool-call cap bounds this); a product with
    no value for a required attribute is excluded."""
    prefs = RankPrefs(
        budget_cents=state.get("budget_cents"),
        brands=frozenset(state.get("brands", [])),
        exclude_slugs=frozenset(state.get("exclude", [])),
        prefer_low_price=state.get("prefer_low_price", False),
    )
    checked = rank(list(candidates.values()), prefs, MAX_SPEC_CHECKS)
    slugs = [card.slug for card in checked]
    specs: dict[str, dict[str, bool | float | str]] = {}
    for start in range(0, len(slugs), SPEC_CHUNK):
        chunk = slugs[start : start + SPEC_CHUNK]
        if len(chunk) == 1 and start > 0:
            chunk = [slugs[start - 1], chunk[0]]  # a comparison needs at least two products
        specs.update(await deps.tools.specs(chunk))
    return {
        card.slug: card
        for card in checked
        if all(requirements.holds(f, specs.get(card.slug, {}).get(f.key)) for f in filters)
    }


async def search(state: TurnState, deps: TurnDeps) -> TurnState:
    """Live catalog search through the registry; filters are validated first."""
    listing = await deps.tools.categories()
    categories = [(c.slug, c.name) for c in listing.categories]
    slugs = {slug for slug, _ in categories}
    parents = {c.slug: c.parent_slug for c in listing.categories}
    proposed = state.get("category")
    head = resolve.head_category(state["text"], categories)
    category = resolve.choose_category(proposed if proposed in slugs else None, head, parents)
    if category is None:
        category = resolve.infer_category(state["text"], categories)
    resolved = await usable_attributes(deps, category, state)
    attributes = resolved.applied
    post_keys = {c.key for c in resolved.post}
    filterable = [a for a in attributes if a.key not in post_keys]
    notices = list(state.get("notices", []))
    if (notice := requirements.notice_for(resolved.unapplied)) is not None:
        notices.append(notice)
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
                    AttributeFilterInput.model_validate(a.model_dump()) for a in filterable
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
        if resolved.post and candidates:
            candidates = await apply_post_filters(deps, candidates, state, resolved.post)
    return {
        "categories": categories,
        "category": category,
        "attributes": attributes,
        "post_filters": resolved.post,
        "unapplied": resolved.unapplied,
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
