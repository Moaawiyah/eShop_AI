"""Graph nodes for products the shopper names (SHOP-128, `realworld` catalog only).

`identify` runs between the intent and its route: the question is compared with the names of the
live catalog first (`named.py`), so the reply is about that product or says that it is not there.
It also reads limits that matter for genuine products: a lowest price, brands to leave out. The
demo catalog has invented names and keeps its earlier behaviour (`identify` returns at once).
"""

from __future__ import annotations

import re

from app.integrations.mcp import ToolError
from app.modules.ai import limits, named, resolve, templates
from app.modules.ai.gateway import ToolGateway
from app.modules.ai.intent import IntentKind
from app.modules.ai.ranking import MAX_RECOMMENDED
from app.modules.ai.tools.schemas import ProductCard, ProductDetailOutput
from app.modules.ai.turn import TurnDeps, TurnState

MAX_SPECIFICATIONS = 8
CHOICE = re.compile(r"\b(?:best|cheapest|least expensive|most|top|good)\b", re.I)
CHEAP = re.compile(r"\b(?:cheap(?:est)?|affordable|least expensive|inexpensive)\b", re.I)
HIGHEST = re.compile(r"\b(?:most expensive|priciest|highest[- ]price\w*)\b", re.I)
WHICH = re.compile(r"\b(?:which|better|versus|vs|or|than)\b", re.I)
WHICH_ONE = re.compile(r"\b(?:which|what)(?: one)?(?: of (?:them|these|those))?\b", re.I)
EITHER = re.compile(r"\b(?:either|neither|also not|and not)\b", re.I)
# "The second one", not "a second monitor" or "all laptops".
POINTS = re.compile(
    r"\b(?:first|second|third|fourth|last) (?:one|option|product|two|three)\b"
    r"|(?<!for )(?<!with )\bboth\b|\bboth of (?:them|these|those)\b"
    r"|^\W*(?:is|does|has|can|will) the (?:first|second|third|fourth)\b(?! gen)"
    r"|\bof the (?:first|second|third|fourth)\b(?! gen)"
    r"|\bthe (?:first|second|third|fourth)(?=\W*$| (?:and|or|with|vs)\b)",
    re.I,
)
ASKS = re.compile(
    r"^\W*(?:(?:and|so|ok|okay|but|then)\W+)*"
    r"(?:is|are|does|do|can|has|will|how|what|when|which|would|why|tell|compare)\b",
    re.I,
)
REQUEST = re.compile(
    r"\b(?:recommend|suggest|find|show|looking|get me|need it (?:for|by)"
    r"|(?:i|we) (?:also |really )?(?:need|want) (?:an?|some|another)|buy (?:an?|another)"
    r"|do you (?:have|sell|carry|stock) (?:an?|any|some|(?!this\b|its\b)\w+s))\b",
    re.I,
)
IT = re.compile(r"\b(?:it|its|it's|this one|that one)\b", re.I)
# What shoppers often ask -> the words that name it in the catalog's attributes.
TOPICS: dict[str, tuple[re.Pattern[str], tuple[str, ...]]] = {
    "battery life or capacity": (re.compile(r"\bbatter(?:y|ies)\b", re.I), ("battery",)),
    "water resistance": (re.compile(r"\bwater|\bip\d\d\b", re.I), ("water",)),
    "weight": (re.compile(r"\bweigh|\bheavy\b", re.I), ("weight",)),
    "5G": (re.compile(r"\b5g\b", re.I), ("5g",)),
    "Bluetooth": (re.compile(r"\bbluetooth\b", re.I), ("bluetooth",)),
    "noise cancelling": (re.compile(r"\bnoise[- ]cancel", re.I), ("noise",)),
    "charging": (re.compile(r"\bcharg(?:e|ing)\b", re.I), ("charging", "power delivery")),
}


async def product(tools: ToolGateway, slug: str) -> ProductDetailOutput | None:
    try:
        return await tools.product(slug)
    except ToolError:
        return None


def card_of(detail: ProductDetailOutput) -> ProductCard:
    return ProductCard(**{name: getattr(detail, name) for name in ProductCard.model_fields})


def shopper_limits(state: TurnState, brands: list[str]) -> TurnState:
    """Limits in the shopper's own words that the demo catalog's rules do not read."""
    text = state["text"]
    update: TurnState = {}
    if CHEAP.search(text):
        update["prefer_low_price"] = True
    if HIGHEST.search(text):
        update["highest_price"] = True
    prices = limits.price_range(limits.without_excluded_brands(text, brands))
    if prices is not None:
        # "over $2000" is no budget, and the model's own summary would say "within your budget".
        update["price_min_cents"], update["budget_cents"] = prices
        update["restated"] = True
    update["brand_names"] = {limits.brand_slug(b): b for b in brands}
    wanted, excluded = limits.brands_named(text, brands)
    if wanted:
        update["brands"] = wanted
    previous = state["conversation"].last_intent
    if previous is not None and excluded and EITHER.search(text):  # "not Vexel either"
        excluded = [*excluded, *(b for b in previous.exclude_brands if b not in excluded)]
        excluded = excluded[: limits.MAX_EXCLUDED]
        update["category"] = state.get("category") or previous.category
        if state.get("budget_cents") is None and "budget_cents" not in update:
            update["budget_cents"] = previous.budget_cents
    elif not excluded and previous is not None and resolve.is_refinement(text):
        excluded = [b for b in previous.exclude_brands if b not in wanted]
    if excluded:
        update["exclude_brands"] = excluded
        update["brands"] = [b for b in wanted or state.get("brands", []) if b not in excluded]
    return update


def _about_it(text: str) -> bool:
    """A question about "it", not a new request that also says "it" ("a laptop, I need it...")."""
    return bool(IT.search(text) and ASKS.search(text) and not REQUEST.search(text))


def _about_shown(text: str) -> bool:
    """ "Which one is the cheapest?" and nothing else named: a choice among the shown products."""
    which = WHICH_ONE.search(text)
    priced = CHEAP.search(text) or HIGHEST.search(text)
    return bool(which and priced and re.search(r"\bone\b|\bof th", which[0], re.I))


async def identify(state: TurnState, deps: TurnDeps) -> TurnState:
    if not deps.verified or state.get("refusal"):
        return {}
    text, kind, shown = state["text"], state.get("kind"), state["conversation"].shown
    names = await deps.reference.product_names()
    unwanted, text = named.ruled_out(text, names)
    # Without the ruled-out products: "not the Apple iPhone 15" does not rule out Apple.
    update = shopper_limits({**state, "text": text}, [n.brand for n in names])
    if unwanted:
        update["exclude"] = [*state.get("exclude", []), *unwanted]
        update["ruled_out"] = True
    if kind is IntentKind.COMPARE:  # `compare` looks the names up itself
        return update
    if WHICH.search(text) and len(named.identify_all(text, names, 2)[0]) == 2:
        return {**update, "kind": IntentKind.COMPARE}  # "Which is better, A or B?"
    found = named.identify(text, names)
    slugs = [m.name.slug for m in found.matches[:MAX_RECOMMENDED]]
    follows = not slugs and not found.missing
    pointed = resolve.referenced(text, shown) if follows and POINTS.search(text) else []
    if len(pointed) == 1:
        slugs = [pointed[0].slug]  # "The second one, how long does the battery last?"
    elif follows and len(shown) == 1 and _about_it(text):
        slugs = [shown[0].slug]  # "Is it waterproof?" after an answer about one product
    elif follows and len(shown) > 1 and _about_shown(text):
        pick = max if HIGHEST.search(text) else min  # "Which one is the cheapest?"
        slugs = [pick(shown, key=lambda s: s.price_cents).slug]
    if slugs:
        update["kind"] = IntentKind.RECOMMEND
        if len(slugs) == 1 or named.is_exact(found.matches):
            detail = await product(deps.tools, slugs[0])
            if detail is not None:
                return {**update, "named": [card_of(detail)], "named_detail": detail}
        else:
            several = await deps.tools.compare(slugs)
            if several is not None:
                return {**update, "named": list(several.products)}
    if named.inside_code(text):  # no filter covers it, so never "these match your request"
        update["notices"] = [*state.get("notices", []), templates.PART_NOTICE]
        update["restated"] = True
    explains = kind is IntentKind.EXPLAIN_SPEC and not CHOICE.search(text)
    if not found.missing and not slugs and not explains:
        update["line"] = named.product_line(text, names, state["text"])
        if update["line"] is not None:
            update["kind"] = IntentKind.RECOMMEND
    if found.missing:
        update["model_missing"] = update["restated"] = True
        update["kind"] = IntentKind.RECOMMEND
    elif kind is IntentKind.EXPLAIN_SPEC and CHOICE.search(text):
        update["restated"] = True
        update["kind"] = IntentKind.RECOMMEND  # "What is the cheapest TV?" asks for a product
    return update


async def describe(state: TurnState, deps: TurnDeps) -> TurnState:
    """Cards of the named products and, when one is meant, its sourced specifications."""
    low, high = state.get("price_min_cents") or 0, state.get("budget_cents")
    cards = [
        card
        for card in state["named"]
        if card.price_cents >= low and (high is None or card.price_cents <= high)
    ]
    if not cards:
        return {
            "mode": "no_match",
            "shown": [],
            "message": templates.OUTSIDE_PRICE.format(name=state["named"][0].name),
            "suggestions": templates.NO_MATCH_SUGGESTIONS,
        }
    result: TurnState = {
        "shown": cards,
        "candidates": {c.slug: c for c in cards},
        "category": cards[0].category_slug,  # "cheaper ones" stays with this type
        "attributes": [],  # the answer is about a product, not about requirements
        "model_text": False,
    }
    detail = state.get("named_detail")
    if detail is None:
        return {**result, "explanation": templates.named_text(len(cards))}
    text = state["text"]
    asked = [
        (label, terms)
        for label, (cue, terms) in TOPICS.items()
        if cue.search(text) and not cue.search(detail.name)
    ]
    in_text = resolve.tokens(text)

    def relevance(name: str) -> int:
        lowered = name.lower()
        if any(term in lowered for _, terms in asked for term in terms):
            return 0
        return 1 if resolve.tokens(name) & in_text else 2

    specs = sorted(detail.specifications, key=lambda s: relevance(s.name))
    unstated = [
        label
        for label, terms in asked
        if not any(term in s.name.lower() for s in specs for term in terms)
    ]
    lead = templates.ONE_OF_SEVERAL if state.get("kind") is IntentKind.COMPARE else ""
    values = [(s.name, s.display) for s in specs[:MAX_SPECIFICATIONS]]
    return {**result, "explanation": lead + templates.product_text(detail.name, values, unstated)}
