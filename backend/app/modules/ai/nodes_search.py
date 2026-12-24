"""Graph nodes for recommendations: search (tools) and rank (code)."""

from __future__ import annotations

import re

from app.integrations.mcp import ToolError, ToolFailedError
from app.modules.ai import followup, leftovers, requirements, resolve, templates
from app.modules.ai.brands import read_brands
from app.modules.ai.budget import read_budget
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.ranking import RankPrefs, eligible, name_slug, rank
from app.modules.ai.tools.schemas import AttributeFilterInput, ProductCard
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.ai.wording import mask, prepare
from app.modules.catalog.search_glossary import CATEGORY_ALIASES

MAX_QUERY_WORDS = 4
GENERIC_FAILURE = "tool_failed"  # the registry's code for an unexpected handler error
WORDS = re.compile(r"[a-z][a-z0-9-]{2,}")
TRUSTED_LABELS = {"ram_gb": "RAM", "storage_gb": "storage"}
MAX_SPEC_CHECKS = 12  # candidates whose specs are read (at most three comparison calls)
SPEC_CHUNK = 4


def query_words(state: TurnState) -> list[str]:
    intent = state.get("intent")
    words = list(intent.keywords) if intent else []
    words += WORDS.findall(state["text"].lower())
    return list(dict.fromkeys(w for w in words if w not in resolve.FILLER))[:MAX_QUERY_WORDS]


def preferences(state: TurnState) -> RankPrefs:
    names = state.get("brand_names", {})
    include, exclude = (
        frozenset(name_slug(names.get(slug, slug)) for slug in slugs)
        for slugs in (state.get("brands", []), state.get("exclude_brands", []))
    )
    return RankPrefs(
        budget_cents=state.get("budget_cents"),
        min_budget_cents=state.get("min_budget_cents"),
        brands=include,
        exclude_brands=exclude,
        exclude_slugs=frozenset(state.get("exclude", [])),
        prefer_low_price=state.get("prefer_low_price", False),
        cheapest=state.get("cheapest", False),
    )


async def usable_attributes(
    deps: TurnDeps, category: str | None, state: TurnState, text: str
) -> requirements.Resolved:
    """Attribute filters to apply for the category, and the requirements that could not be."""
    schema = await deps.reference.attributes(category) if category else []
    return requirements.resolve(
        text,
        schema,
        trusted=state.get("attributes", []),
        proposed=state.get("proposed_attributes", []),
        trusted_labels=TRUSTED_LABELS,
    )


def not_applied(
    state: TurnState, category: str | None, text: str, resolved: requirements.Resolved
) -> list[str]:
    """What the resolver could not apply, plus the words of the message nothing understood.
    Without a category the words are the keyword query itself, so they are applied."""
    found = list(resolved.unapplied)
    if category is None:  # the words are the search query; sizes and numbers are not in it
        return found + leftovers.measurements(mask(text, resolved.spans))
    words = followup.category_words(
        category, state.get("categories", []), state.get("parents", {}), CATEGORY_ALIASES
    )
    remaining = mask(text, resolved.spans)
    for phrase in sorted(words, key=len, reverse=True):
        spans = [m.span() for m in re.finditer(rf"\b{re.escape(phrase)}s?\b", remaining)]
        remaining = mask(remaining, spans)
    covered = prepare(" ".join(found))
    consumed = [w for name in state.get("unknown_brands", []) for w in name.lower().split()]
    consumed += [a.key.removesuffix("_gb") for a in resolved.applied]  # "more storage" applied
    if any(a.key == "cpu" for a in resolved.applied):
        consumed.append("processor")  # "a processor from X", applied as the processor
    left = leftovers.unapplied_phrases(remaining, consumed)
    return found + [p for p in left if p not in covered]


def conflicts(state: TurnState, resolved: requirements.Resolved) -> str | None:
    """The question to ask when the request cannot be true or its budget cannot be read."""
    said = state.get("budget_hint")
    if said is not None and said.problem is not None:
        return templates.ASK_CURRENCY if said.problem == "currency" else templates.ASK_BUDGET
    low, high = state.get("min_budget_cents"), state.get("budget_cents")
    if low is not None and high is not None and low > high:
        return templates.ASK_PRICE_RANGE
    if unsure := state.get("unsure_brands"):
        sold = state.get("brand_names", {})
        return templates.ask_brand([sold.get(b, b) for b in unsure])
    names = list(resolved.conflicts)
    if set(state.get("brands", [])) & set(state.get("exclude_brands", [])):
        names.append("brand")
    return templates.ask_conflict(names) if names else None


async def apply_post_filters(
    deps: TurnDeps,
    candidates: dict[str, ProductCard],
    state: TurnState,
    filters: list[AttributeConstraint],
) -> dict[str, ProductCard]:
    """Keep the candidates whose spec values satisfy filters the catalog cannot apply itself.
    Only the best-ranked candidates are checked (the tool-call cap bounds this); a product with
    no value for a required attribute is excluded."""
    checked = rank(list(candidates.values()), preferences(state), MAX_SPEC_CHECKS)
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


async def find_candidates(
    deps: TurnDeps,
    state: TurnState,
    category: str | None,
    filters: list[AttributeConstraint],
) -> dict[str, ProductCard]:
    """One search per filter set (alternative sizes need several), while tool calls remain."""
    found: dict[str, ProductCard] = {}
    for one in requirements.alternatives(filters):
        if found and deps.tools.remaining < 1:
            break
        found |= await _search_pages(deps, state, category, one)
    return found


async def _search_pages(
    deps: TurnDeps,
    state: TurnState,
    category: str | None,
    filters: list[AttributeConstraint],
) -> dict[str, ProductCard]:
    """The live search. Exclusions are applied here in code, so further pages are read while a
    page holds nothing eligible and tool calls remain."""
    query = None if category else " ".join(query_words(state)) or None
    if not category and not query:
        return {}
    page, found = 1, dict[str, ProductCard]()
    while True:
        try:
            result = await deps.tools.search(
                query=query,
                category=category,
                brands=state.get("brands", [])[:5],
                price_max_cents=state.get("budget_cents"),
                price_min_cents=state.get("min_budget_cents"),
                availability=["in_stock", "low_stock"],
                attributes=[AttributeFilterInput.model_validate(a.model_dump()) for a in filters],
                sort=None
                if query
                else ("price_asc" if state.get("prefer_low_price") else "rating"),
                page=page,
            )
        except ToolFailedError as error:
            if error.code == GENERIC_FAILURE:
                raise AssistantDegraded("provider_unavailable", "catalog_unavailable") from None
            return found
        except ToolError:
            return found
        found |= {card.slug: card for card in result.items}
        usable = eligible(found.values(), preferences(state))
        if usable or page >= result.total_pages or deps.tools.remaining < 2:
            return found
        page += 1


async def search(state: TurnState, deps: TurnDeps) -> TurnState:
    """Resolve the requirements against the category, then search through the registry."""
    category = state.get("category")
    prepared = prepare(state["text"])
    if category is None:
        category = resolve.infer_category(state["text"], state.get("categories", []))
    text = mask(prepared, read_budget(prepared).spans)
    names = state.get("brand_names", {})
    # a brand name is not also a specification ("Vexel laptop" is not "with a Vexel processor")
    text = mask(text, read_brands(text, list(names.items())).spans)
    resolved = await usable_attributes(deps, category, state, text)
    notices = list(state.get("notices", []))
    if dropped := state.get("dropped_brands"):
        notices.append(templates.dropped_brand_notice([names.get(b, b) for b in dropped]))
    if unknown := state.get("unknown_brands"):
        notices.append(templates.unknown_brand_notice(unknown))
    unapplied = not_applied(state, category, text, resolved)
    if len(state.get("brands", [])) > 5:
        unapplied.append("more than five brands")
    if (notice := requirements.notice_for(unapplied)) is not None:
        notices.append(notice)
    update: TurnState = {
        "category": category,
        "attributes": resolved.applied,
        "post_filters": resolved.post,
        "unapplied": [*unapplied, *state.get("unknown_brands", [])],
        "notices": notices,
        "question": conflicts(state, resolved),
        "candidates": {},
    }
    if update["question"] is not None:  # ask first: nothing is searched or recommended
        return update
    post_keys = {c.key for c in resolved.post}
    filterable = [a for a in resolved.applied if a.key not in post_keys]
    candidates = await find_candidates(deps, state, category, filterable)
    if resolved.post and candidates:
        candidates = await apply_post_filters(deps, candidates, state, resolved.post)
    update["candidates"] = candidates
    return update


async def rank_candidates(state: TurnState, deps: TurnDeps) -> TurnState:
    return {"shown": rank(list(state.get("candidates", {}).values()), preferences(state))}
