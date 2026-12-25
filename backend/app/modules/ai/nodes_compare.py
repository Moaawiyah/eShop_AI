"""Graph node for comparisons (FR-AI-005): up to four products, side by side, from the tools.

A product is compared only when it is the one named (`compare_names`). What cannot be found,
fits several products or is no longer available is said so, and what remains is compared.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

from app.modules.ai import resolve, templates
from app.modules.ai.compare_index import name_index
from app.modules.ai.compare_match import Kind, Mention, read
from app.modules.ai.gateway import ProductName
from app.modules.ai.state import ShownRef
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.catalog import MAX_COMPARE

SEARCH_PAGE = 20


@dataclass(slots=True)
class Picked:
    products: dict[str, str] = field(default_factory=dict)  # slug -> catalog name
    notices: list[str] = field(default_factory=list)


def _referenced(text: str, shown: list[ShownRef], named: int) -> list[ShownRef]:
    """Products of the previous answer the message points at. With two names of its own, "each"
    or "them" does not add the earlier products."""
    ordinal = any(re.search(rf"\b{word}\b", text.lower()) for word in resolve.ORDINALS)
    if named >= 2 and not ordinal:
        return []
    return resolve.referenced(text, shown)


def _notice(mention: Mention) -> str:
    names = [p.name for p in mention.products]
    if mention.kind is Kind.UNPLACED:
        return templates.unplaced_words(mention.label)
    if mention.kind is Kind.MISSING:
        return templates.product_not_found(mention.label)
    if mention.kind is Kind.SEVERAL:
        return templates.ambiguous_product(mention.label, names)
    return templates.unsure_product(mention.label, names)


async def _confirm(product: ProductName, picked: Picked, deps: TurnDeps) -> None:
    """A named product is looked up through the search tool, so a failed search is reported as
    one. Only a product the tools no longer return is called unavailable."""
    found = await deps.tools.search(query=product.name, page_size=SEARCH_PAGE)
    listed = any(card.slug == product.slug for card in found.items)
    if listed or await deps.tools.specs([product.slug]):
        picked.products.setdefault(product.slug, product.name)
    else:
        picked.notices.append(templates.product_unavailable(product.name))


async def _pick(text: str, state: TurnState, deps: TurnDeps) -> Picked:
    reference = deps.reference
    index = await name_index(await reference.names_version(), reference.product_names)
    reading = await asyncio.to_thread(read, text, index)  # CPU work, off the event loop
    mentions = reading.mentions
    named = [m for m in mentions if m.kind is Kind.FOUND]
    picked = Picked()
    for ref in _referenced(text, state["conversation"].shown, len(named)):
        picked.products[ref.slug] = ref.name
    if len(named) > MAX_COMPARE:
        picked.notices.append(templates.compare_limit(MAX_COMPARE))
    for mention in named[:MAX_COMPARE]:
        await _confirm(mention.products[0], picked, deps)
    doubts = [_notice(m) for m in mentions if m.kind is not Kind.FOUND]
    picked.notices += doubts[:MAX_COMPARE]
    if reading.left_out or len(doubts) > MAX_COMPARE:
        picked.notices.append(templates.names_left_out())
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
