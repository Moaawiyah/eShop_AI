"""Graph nodes for recommendations: search (tools) and rank (code)."""

from __future__ import annotations

import re

from app.modules.ai import followup, leftovers, requirements, resolve, templates
from app.modules.ai.brands import read_brands
from app.modules.ai.budget import read_budget
from app.modules.ai.candidates import apply_post_filters, find_candidates, nothing_to_search
from app.modules.ai.ranking import RankPrefs, name_slug, rank
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.ai.wording import mask, prepare
from app.modules.catalog.search_glossary import CATEGORY_ALIASES

TRUSTED_LABELS = {"ram_gb": "RAM", "storage_gb": "storage"}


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
    if said is not None and said.ask_cents is not None:
        return templates.ASK_DIRECTION_AGAIN if said.again else templates.ASK_DIRECTION
    if said is not None and said.problem is not None:
        if said.again:
            return templates.ASK_BUDGET_AGAIN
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


async def search(state: TurnState, deps: TurnDeps) -> TurnState:
    """Resolve the requirements against the category, then search through the registry."""
    category = state.get("category")
    prepared = prepare(state["text"])
    if category is None:
        category = resolve.infer_category(state["text"], state.get("categories", []))
    hint = state.get("budget_hint")  # covers the whole of an answer to the price question
    text = mask(prepared, [*read_budget(prepared).spans, *(hint.spans if hint else ())])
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
    if unanswered := state.get("unanswered_brands"):
        notices.append(templates.unanswered_brand_notice([names.get(b, b) for b in unanswered]))
    notices += [
        text
        for key, text in (
            ("kept_limit", templates.KEPT_LIMIT_NOTICE),
            ("no_limit", templates.NO_LIMIT_NOTICE),
        )
        if state.get(key)
    ]
    if (dropped_minimum := state.get("dropped_minimum")) is not None:
        notices.append(templates.dropped_minimum_notice(dropped_minimum))
    if (notice := requirements.notice_for(unapplied)) is not None:
        notices.append(notice)
    update: TurnState = {
        "category": category,
        "attributes": resolved.applied,
        "post_filters": resolved.post,
        "unapplied": [*unapplied, *state.get("unknown_brands", [])],
        "notices": notices,
        "question": conflicts(state, resolved)
        or (templates.ASK_KIND if category is None and nothing_to_search(state) else None),
        "candidates": {},
    }
    if update["question"] is not None:  # ask first: nothing is searched or recommended
        return update
    post_keys = {c.key for c in resolved.post}
    filterable = [a for a in resolved.applied if a.key not in post_keys]
    prefs = preferences(state)
    found = await find_candidates(
        deps, state, category, filterable, prefs, reserve=1 if resolved.post else 0
    )
    candidates = found.cards
    if found.unsearched:
        update["notices"] = [*notices, templates.unsearched_sizes_notice(found.unsearched)]
    if resolved.post and candidates:
        candidates = await apply_post_filters(deps, candidates, resolved.post, prefs)
    update["candidates"] = candidates
    return update


async def rank_candidates(state: TurnState, deps: TurnDeps) -> TurnState:
    return {"shown": rank(list(state.get("candidates", {}).values()), preferences(state))}
