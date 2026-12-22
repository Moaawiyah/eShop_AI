"""Graph nodes for recommendations: search (tools) and rank (code)."""

from __future__ import annotations

import re
from collections import Counter

from app.integrations.mcp import ToolError, ToolFailedError
from app.modules.ai import requirements, resolve, templates
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.product_lines import (
    applied_limits,
    asks_for_line,
    line_cards,
    wish_for_line,
    within,
)
from app.modules.ai.ranking import RankPrefs, rank
from app.modules.ai.tools.schemas import AttributeFilterInput, ProductCard, SortOrder
from app.modules.ai.turn import TurnDeps, TurnState

MAX_QUERY_WORDS = 4
MOUSE = re.compile(r"\bmouse\b", re.IGNORECASE)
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
    trusted = list(state.get("attributes", []))
    if deps.verified and category:
        wanted = requirements.named_values(state["text"])
        trusted += [c for c in wanted if c.key not in {t.key for t in trusted}]
    resolved = requirements.resolve(
        state["text"],
        schema,
        trusted=trusted,
        proposed=state.get("proposed_attributes", []),
        trusted_labels=TRUSTED_LABELS | (requirements.VALUE_LABELS if deps.verified else {}),
        values_cover=deps.verified,
    )
    return requirements.nominal_sizes(resolved, schema) if deps.verified else resolved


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
        exclude_brands=frozenset(state.get("exclude_brands", [])),
        exclude_slugs=frozenset(state.get("exclude", [])),
        prefer_low_price=state.get("prefer_low_price", False),
    )
    limit = MAX_SPEC_CHECKS
    if deps.verified:  # looking up a name may have used a call
        limit = min(limit, deps.tools.remaining * SPEC_CHUNK)
    checked = rank(list(candidates.values()), prefs, limit)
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


def _sort(state: TurnState, fallback: SortOrder) -> SortOrder:
    if state.get("prefer_low_price"):
        return "price_asc"
    return "price_desc" if state.get("highest_price") else fallback


async def search(state: TurnState, deps: TurnDeps) -> TurnState:
    """Live catalog search through the registry; filters are validated first."""
    listing = await deps.tools.categories()
    categories = [(c.slug, c.name) for c in listing.categories]
    slugs = {slug for slug, _ in categories}
    parents = {c.slug: c.parent_slug for c in listing.categories}
    line, text, proposed = state.get("line"), state["text"], state.get("category")
    wish = wish_for_line(text, line) if line is not None else None
    if wish is not None:  # "a mouse for my MacBook" is about mice, not laptops
        line, text, proposed = None, wish, None
    head = resolve.head_category(text, categories)
    category = resolve.choose_category(proposed if proposed in slugs else None, head, parents)
    if category is None:
        category = resolve.infer_category(text, categories)
    if category is None and deps.verified and MOUSE.search(text) and "mice" in slugs:
        category = "mice"  # the one category whose slug is not the shopper's word
    of_line: list[ProductCard] = []
    if line is not None:
        family = {slug for slug in slugs if within(slug, category, parents)}
        cards = await line_cards(state, deps, line)
        of_line = [c for c in cards if c.category_slug in family]  # "a Galaxy tablet"
        if category is None or (not of_line and asks_for_line(state["text"], line, categories)):
            of_line = cards
        # otherwise the line is only context: "a charger for a MacBook" asks for a charger
    if of_line:  # its attributes are checked on the products' own specifications
        category = Counter(c.category_slug for c in of_line).most_common(1)[0][0]
    resolved = await usable_attributes(deps, category, state)
    schema = await deps.reference.attributes(category) if deps.verified and category else []
    attributes = resolved.applied
    post_keys = {c.key for c in resolved.post}
    filterable = [a for a in attributes if a.key not in post_keys]
    notices = list(state.get("notices", []))
    if (notice := requirements.notice_for(resolved.unapplied)) is not None:
        notices.append(notice)
    if state.get("model_missing"):
        if category is None:  # nothing else to go on: say so instead of guessing
            return {"candidates": {}, "explanation": templates.MODEL_MISSING, "notices": notices}
        notices.append(templates.MODEL_MISSING_NOTICE)
    query = None if category else " ".join(query_words(state)) or None
    fallback_sort: SortOrder = "rating" if deps.ratings else "newest"
    candidates = {}
    if of_line:
        candidates = {c.slug: c for c in of_line}
        if attributes:
            candidates = await apply_post_filters(deps, candidates, state, attributes)
    elif category or query:
        try:
            result = await deps.tools.search(
                query=query,
                category=category,
                brands=state.get("brands"),
                price_min_cents=state.get("price_min_cents"),
                price_max_cents=state.get("budget_cents"),
                availability=["in_stock", "low_stock"],
                attributes=[
                    AttributeFilterInput.model_validate(a.model_dump()) for a in filterable
                ],
                sort=None if query else _sort(state, fallback_sort),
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
    found: TurnState = {
        "categories": categories,
        "category": category,
        "attributes": attributes,
        "post_filters": resolved.post,
        "unapplied": resolved.unapplied,
        "candidates": candidates,
        "notices": notices,
        "by_relevance": bool(query) and deps.verified,
    }
    if deps.verified:
        names = dict(categories)
        subject = line[0] if of_line and line else names.get(category or "")
        labels = [a.name for a in schema if a.key in {c.key for c in attributes}]
        found["applied"] = applied_limits(state, subject, labels)
    return found


async def rank_candidates(state: TurnState, deps: TurnDeps) -> TurnState:
    prefs = RankPrefs(
        budget_cents=state.get("budget_cents"),
        brands=frozenset(state.get("brands", [])),
        exclude_brands=frozenset(state.get("exclude_brands", [])),
        exclude_slugs=frozenset(state.get("exclude", [])),
        prefer_low_price=state.get("prefer_low_price", False),
        keep_order=state.get("by_relevance", False),
    )
    return {"shown": rank(list(state.get("candidates", {}).values()), prefs)}
