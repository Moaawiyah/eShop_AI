"""The live search for candidates, within the turn's tool-call cap."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.integrations.mcp import ToolFailedError
from app.modules.ai import leftovers, requirements, resolve
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.gateway import GENERIC_FAILURE
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.ranking import RankPrefs, eligible, rank
from app.modules.ai.tools.schemas import AttributeFilterInput, ProductCard, SearchProductsOutput
from app.modules.ai.turn import TurnDeps, TurnState

MAX_QUERY_WORDS = 4
WORDS = re.compile(r"[a-z][a-z0-9-]{2,}")
MAX_SPEC_CHECKS = 12  # candidates whose specs are read (at most three comparison calls)
SPEC_CHUNK = 4


@dataclass(frozen=True, slots=True)
class Found:
    cards: dict[str, ProductCard] = field(default_factory=dict)
    unsearched: tuple[str, ...] = ()  # alternative sizes the tool-call cap left no call for


def _words(state: TurnState) -> list[str]:
    intent = state.get("intent")
    words = list(intent.keywords) if intent else []
    words += WORDS.findall(state["text"].lower())
    return list(dict.fromkeys(w for w in words if w not in resolve.FILLER))


def query_words(state: TurnState) -> list[str]:
    return _words(state)[:MAX_QUERY_WORDS]


def nothing_to_search(state: TurnState) -> bool:
    """No word names anything: only a price, or small talk ("something good under $500")."""
    return all(word in leftovers.STOPWORDS for word in _words(state))


async def _page(
    deps: TurnDeps,
    state: TurnState,
    category: str | None,
    filters: list[AttributeConstraint],
    page: int,
) -> SearchProductsOutput | None:
    query = None if category else " ".join(query_words(state)) or None
    if not category and not query:
        return None
    try:
        return await deps.tools.search(
            query=query,
            category=category,
            brands=state.get("brands", [])[:5],
            price_max_cents=state.get("budget_cents"),
            price_min_cents=state.get("min_budget_cents"),
            availability=["in_stock", "low_stock"],
            attributes=[AttributeFilterInput.model_validate(a.model_dump()) for a in filters],
            sort=None if query else ("price_asc" if state.get("prefer_low_price") else "rating"),
            page=page,
        )
    except ToolFailedError as error:  # the gateway abandons the turn on any other failed call
        if error.code == GENERIC_FAILURE:
            raise AssistantDegraded("provider_unavailable", "catalog_unavailable") from None
        return None


async def find_candidates(
    deps: TurnDeps,
    state: TurnState,
    category: str | None,
    filters: list[AttributeConstraint],
    prefs: RankPrefs,
    *,
    reserve: int,
) -> Found:
    """One search per filter set (alternative sizes need several): every set gets its first
    page before any further page is read. `reserve` calls are kept for the spec checks.

    Exclusions are applied in code, so further pages are read while nothing found is eligible
    and tool calls remain."""
    sets = requirements.alternatives(filters)
    cards: dict[str, ProductCard] = {}
    more: list[tuple[list[AttributeConstraint], int]] = []  # (filters, pages)
    unsearched: list[str] = []
    for index, one in enumerate(sets):
        if index and deps.tools.remaining <= reserve:
            unsearched = requirements.sizes_of(filters)[index:]
            break
        result = await _page(deps, state, category, one, 1)
        if result is not None:
            cards |= {card.slug: card for card in result.items}
            more.append((one, result.total_pages))
    for one, pages in more:
        for page in range(2, pages + 1):
            if eligible(cards.values(), prefs) or deps.tools.remaining < 2:
                return Found(cards, tuple(unsearched))
            result = await _page(deps, state, category, one, page)
            if result is None:
                break
            cards |= {card.slug: card for card in result.items}
    return Found(cards, tuple(unsearched))


async def apply_post_filters(
    deps: TurnDeps,
    candidates: dict[str, ProductCard],
    filters: list[AttributeConstraint],
    prefs: RankPrefs,
) -> dict[str, ProductCard]:
    """Keep the candidates whose spec values satisfy filters the catalog cannot apply itself.
    Only the best-ranked candidates are checked (the tool-call cap bounds this); a product with
    no value for a required attribute is excluded."""
    checked = rank(list(candidates.values()), prefs, MAX_SPEC_CHECKS)
    slugs = [card.slug for card in checked]
    specs: dict[str, dict[str, bool | float | str]] = {}
    for start in range(0, len(slugs), SPEC_CHUNK):
        if start and deps.tools.remaining < 1:
            break
        chunk = slugs[start : start + SPEC_CHUNK]
        if len(chunk) == 1 and start > 0:
            chunk = [slugs[start - 1], chunk[0]]  # a comparison needs at least two products
        specs.update(await deps.tools.specs(chunk))
    return {
        card.slug: card
        for card in checked
        if all(requirements.holds(f, specs.get(card.slug, {}).get(f.key)) for f in filters)
    }
