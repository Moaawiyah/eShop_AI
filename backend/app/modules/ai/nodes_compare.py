"""Graph node for comparisons (FR-AI-005): up to four products, side by side, from the tools.

A product is compared only when it is the one named (`compare_names`). What cannot be found,
fits several products or is no longer available is said so, and what remains is compared.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.modules.ai import compare_names, resolve, templates
from app.modules.ai.state import ShownRef
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.catalog import MAX_COMPARE

SEARCH_PAGE = 20


@dataclass(slots=True)
class Picked:
    products: dict[str, str] = field(default_factory=dict)  # slug -> catalog name
    notices: list[str] = field(default_factory=list)


def _referenced(text: str, shown: list[ShownRef], names: list[str]) -> list[ShownRef]:
    """Products of the previous answer the message points at. With two names of its own, "each"
    or "them" does not add the earlier products."""
    ordinal = any(re.search(rf"\b{word}\b", text.lower()) for word in resolve.ORDINALS)
    if len(names) >= 2 and not ordinal:
        return []
    return resolve.referenced(text, shown)


async def _pick(text: str, state: TurnState, deps: TurnDeps) -> Picked:
    names = compare_names.phrases(text)
    picked = Picked()
    for ref in _referenced(text, state["conversation"].shown, names):
        picked.products[ref.slug] = ref.name
    if len(names) > MAX_COMPARE:
        picked.notices.append(templates.compare_limit(MAX_COMPARE))
    for phrase in names[:MAX_COMPARE]:
        found = await deps.tools.search(query=compare_names.query(phrase), page_size=SEARCH_PAGE)
        fitting = compare_names.matches(phrase, found.items)
        if len(fitting) == 1:
            picked.products[fitting[0].slug] = fitting[0].name
        elif fitting:
            picked.notices.append(templates.ambiguous_product(phrase, [c.name for c in fitting]))
        else:
            picked.notices.append(templates.product_not_found(phrase))
    return picked


async def _drop_unavailable(picked: Picked, deps: TurnDeps) -> None:
    """After a refused comparison: name what has left the catalog since it was shown. One tool
    call stays reserved for the comparison itself."""
    for slug, name in list(picked.products.items()):
        if deps.tools.remaining <= 1:
            return
        if not await deps.tools.specs([slug]):
            del picked.products[slug]
            picked.notices.append(templates.product_unavailable(name))


async def compare(state: TurnState, deps: TurnDeps) -> TurnState:
    picked = await _pick(state["text"], state, deps)
    notices = [*state.get("notices", []), *picked.notices]
    if len(picked.products) > MAX_COMPARE:
        notices.append(templates.compare_limit(MAX_COMPARE))
        picked.products = dict(list(picked.products.items())[:MAX_COMPARE])
    notices = list(dict.fromkeys(notices))
    result = None
    if len(picked.products) >= 2:
        result = await deps.tools.compare(list(picked.products))
        if result is None:
            before = len(picked.notices)
            await _drop_unavailable(picked, deps)
            notices += picked.notices[before:]
            if len(picked.products) >= 2:
                result = await deps.tools.compare(list(picked.products))
    if result is None:
        return {
            "comparison": None,
            "shown": [],
            "notices": notices,
            "explanation": templates.nothing_to_compare(
                list(picked.products.values()), reported=bool(picked.notices)
            ),
        }
    notices += [
        templates.out_of_stock(c.name) for c in result.products if c.availability == "out_of_stock"
    ]
    return {
        "comparison": result,
        "shown": list(result.products),
        "candidates": {c.slug: c for c in result.products},
        "notices": notices,
        "explanation": templates.comparison_text(result),
    }
