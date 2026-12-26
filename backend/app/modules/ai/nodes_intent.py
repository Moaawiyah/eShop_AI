"""Graph nodes that understand the request: guard and parse_intent."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from app.modules.ai import followup, prompts, resolve
from app.modules.ai.answers import answered_side
from app.modules.ai.brand_answer import Answer, read_answer
from app.modules.ai.brands import Brands, read_brands
from app.modules.ai.budget import Budget, Problem, read_budget
from app.modules.ai.intent import Intent, IntentKind
from app.modules.ai.refusal import RefusalReason, classify
from app.modules.ai.state import Conversation, StoredIntent
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.ai.wording import mask, prepare

ANY_PRICE = re.compile(
    r"\b(?:no (?:budget|price) ?(?:limit)?$|any (?:price|budget)|no budget limit|no price limit"
    r"|(?:price|budget) (?:does not|doesn't) matter)\b"
)
REPLACES = re.compile(r"\b(?:actually|instead|from now on|new budget|change)\b")
MAX_BRAND_FILTER = 5  # the search tool's limit


@dataclass(frozen=True, slots=True)
class CatalogNames:
    categories: Sequence[tuple[str, str]] = ()
    parents: dict[str, str | None] = field(default_factory=dict)
    brands: Sequence[tuple[str, str]] = ()


async def guard(state: TurnState, deps: TurnDeps) -> TurnState:
    """Deterministic refusal before any model call (account, order, payment, admin, stock
    counts, instruction override, off-topic, card numbers, typed secrets)."""
    if state.get("card_detected"):
        return {"refusal": RefusalReason.CARD_NUMBER}
    if state.get("secret_detected"):
        return {"refusal": RefusalReason.SECRET}
    if state.get("private_detected"):  # strict privacy: nothing reaches a model
        return {"refusal": RefusalReason.PRIVATE_DETAILS}
    return {"refusal": classify(state["text"])}


def _limits(
    said: Budget, previous: StoredIntent | None, text: str
) -> tuple[int | None, int | None]:
    """(max, min): what this message says, else what the conversation already had. A new
    maximum below the old minimum replaces it; a stored maximum is never dropped here."""
    maximum, minimum = said.max_cents, said.min_cents
    if previous is None or _any_price(previous, text):
        return maximum, minimum
    old_max, old_min = previous.budget_cents, previous.min_budget_cents
    if maximum is None and not (_replaces(previous, text) and minimum and old_max
                                and old_max < minimum):  # fmt: skip
        maximum = old_max
    if minimum is None and not (said.max_cents and old_min and old_min > said.max_cents):
        minimum = old_min
    return maximum, minimum


def _any_price(previous: StoredIntent | None, text: str) -> bool:
    open_question = previous is not None and previous.asked_price_cents is not None
    return bool(ANY_PRICE.search(text)) or (open_question and answered_side(text) == "any")


def _replaces(previous: StoredIntent | None, text: str) -> bool:
    """Does the message say outright that the earlier limit is over?"""
    asked = previous is not None and previous.asked_price_cents
    return bool(REPLACES.search(text)) or bool(asked and answered_side(text))


def _price_answer(said: Budget, previous: StoredIntent | None, text: str) -> Budget:
    """This message read as the answer to "up to, from, or any price?"."""
    asked = previous.asked_price_cents if previous else None
    side = answered_side(text) if asked else None
    if side not in ("max", "min"):
        return said
    whole = ((0, len(text)),)
    return Budget(max_cents=asked if side == "max" else None,
                  min_cents=asked if side == "min" else None, spans=whole)  # fmt: skip


def _price_turn(
    said: Budget, previous: StoredIntent | None, text: str, *, new_subject: bool
) -> tuple[Budget, TurnState]:
    """What the message's prices do to the conversation: kept, asked about, or left open."""
    notes: TurnState = {}
    if previous is None:
        return said, notes
    old_max, old_min = previous.budget_cents, previous.min_budget_cents
    limited = old_max is not None or old_min is not None
    # a doubtful amount below the stored maximum may be a tighter budget: ask, never drop it
    tighter = said.doubted_cents is not None and not (old_max and said.doubted_cents >= old_max)
    if said.unwished and limited and not tighter and not _replaces(previous, text):  # a complaint
        return Budget(spans=said.spans), {"kept_limit": True}
    crosses = said.max_cents is None and said.min_cents and old_max and old_max < said.min_cents
    if crosses and not _replaces(previous, text):
        return Budget(problem="direction", spans=said.spans, ask_cents=said.min_cents), notes
    asked = previous.asked_price_cents
    silent = said.problem is None and said.max_cents is None and said.min_cents is None
    if asked is None or not silent or _any_price(previous, text):
        return said, notes
    if new_subject:  # results without a price question: say that no limit holds
        return said, {} if limited else {"no_limit": True}
    problem: Problem = "direction" if asked else "amount"
    return Budget(problem=problem, ask_cents=asked or None, again=True), notes


SAME_BRAND = re.compile(r"\bsame (?:brand|make|manufacturer)\b")


def _brand_filter(
    said: Brands, previous: StoredIntent | None, *, keep_wanted: bool
) -> tuple[list[str], list[str]]:
    old_in = previous.brands if previous else []
    old_out = previous.exclude_brands if previous else []
    if said.any_brand:
        return [], []
    carried = [b for b in old_in if b not in said.exclude]
    include = list(said.include) or (carried if keep_wanted and not said.other_brands else [])
    # naming a brand ends an earlier exclusion; both in one message is a contradiction to ask about
    kept_out = [b for b in old_out if b not in said.include]
    replaced = [b for b in old_in if b not in said.include] if said.replace else []
    exclude = list(dict.fromkeys([*said.exclude, *replaced, *kept_out]))
    include = [b for b in include if b not in said.unsure]
    return include, exclude[:40]


def _answered(said: Brands, previous: StoredIntent | None, text: str) -> tuple[Brands, list[str]]:
    """This message read as the answer to "Should I leave out X?", and the brands still
    unanswered (the message is about something else)."""
    asked = previous.asked_brands if previous else []
    named = {*said.include, *said.exclude, *said.unsure}
    if not asked or said.any_brand or said.other_brands or named & set(asked):
        return said, []
    answer = read_answer(text)
    if answer is Answer.LEAVE_OUT:
        return replace(said, exclude=(*said.exclude, *asked)), []
    if answer is Answer.INCLUDE:
        return replace(said, include=(*said.include, *asked)), []
    return said, [] if answer is Answer.NO else list(asked)


def merge_with_history(
    intent: Intent,
    text: str,
    conversation: Conversation,
    budget_hint: Budget | None = None,
    catalog: CatalogNames | None = None,
) -> TurnState:
    """Combine the model's proposal with the shopper's own words and the stored state.

    * price limits are only what the shopper wrote (or a "cheaper" refinement of the previous
      one); brands must be named by the shopper; sizes come from the text;
    * a follow-up keeps category, budget, brands and specifications unless the message changes
      them; asking for an unrelated product type keeps only the budget and the brands."""
    catalog = catalog or CatalogNames()
    prepared = prepare(text)
    previous = conversation.last_intent
    spans = _price_answer(read_budget(prepared), previous, prepared).spans
    said = _price_answer(budget_hint or read_budget(prepared), previous, prepared)
    brands = read_brands(mask(prepared, spans), catalog.brands)
    masked = mask(prepared, [*spans, *brands.spans])
    named = followup.named_category(masked, catalog.categories, has_previous=previous is not None)
    before = previous.category if previous else None
    # budget and brands are the shopper's; category and specifications belong to the product
    same_product = previous is not None and followup.continues(
        prepared, named, before, catalog.parents
    )
    product = previous if same_product else None
    before = before if same_product else None
    valid = {slug for slug, _ in catalog.categories}
    proposed = intent.category if intent.category in valid or not valid else None
    if named:
        keep = before or proposed
        category = resolve.choose_category(keep, named, catalog.parents)
    else:
        category = before or proposed
    # a brand asked for with one kind of product is not assumed for an unrelated one
    old = previous.category if previous else None
    unrelated = (
        old is not None
        and category is not None
        and not (
            category in resolve.lineage(old, catalog.parents)
            or old in resolve.lineage(category, catalog.parents)
        )
    )
    new_subject = bool(
        named or brands.include or brands.exclude or resolve.attribute_hints(prepared)
    )
    said, price_notes = _price_turn(said, previous, prepared, new_subject=new_subject)
    maximum, minimum = _limits(said, previous, prepared)
    dropped_minimum = None
    if unrelated and said.min_cents is None and minimum is not None:
        dropped_minimum, minimum = minimum, None
    brands, unanswered = _answered(brands, previous, prepared)
    cheaper = resolve.wants_cheaper(prepared)
    exclude: list[str] = []
    if cheaper and product and conversation.shown:
        cheaper_than = max(s.price_cents for s in conversation.shown) - 1
        maximum = min(maximum, cheaper_than) if maximum else cheaper_than
        exclude = [s.slug for s in conversation.shown]
    inherited = product.attributes if product else []
    owned = followup.FOR_OWNED.search(masked) is not None  # "more RAM for my laptop"
    attributes = resolve.merge_attributes(
        inherited,
        resolve.attribute_hints(prepared),
        [] if owned else resolve.raise_minimum(prepared, inherited),
        limit=None,
    )  # trusted; the model's proposals are checked against the category schema in `search`
    keep_wanted = not unrelated or SAME_BRAND.search(prepared) is not None
    include, excluded = _brand_filter(brands, previous, keep_wanted=keep_wanted)
    dropped = [] if keep_wanted or include or previous is None else previous.brands
    if brands.any_brand or brands.other_brands:
        dropped = []
    return {
        **price_notes,
        "dropped_brands": [b for b in dropped if b not in excluded],
        "intent": intent,
        "kind": intent.kind,
        "category": category,
        "budget_cents": maximum,
        "min_budget_cents": minimum,
        "budget_hint": said,
        "brands": include,
        "exclude_brands": excluded,
        "unknown_brands": list(brands.unknown),
        "unsure_brands": list(brands.unsure),
        "unanswered_brands": unanswered,
        "dropped_minimum": dropped_minimum,
        "attributes": attributes,
        "proposed_attributes": list(intent.attributes),
        "exclude": exclude,
        "prefer_low_price": cheaper or bool(resolve.CHEAPEST.search(prepared)),
        "cheapest": bool(resolve.CHEAPEST.search(prepared)),
    }


async def _catalog_names(deps: TurnDeps) -> CatalogNames:
    listing = await deps.tools.categories()
    return CatalogNames(
        categories=[(c.slug, c.name) for c in listing.categories],
        parents={c.slug: c.parent_slug for c in listing.categories},
        brands=await deps.reference.brands(),
    )


async def parse_intent(state: TurnState, deps: TurnDeps) -> TurnState:
    """One structured model call (validated, one retry in the port, then degraded)."""
    conversation = state["conversation"]
    system = prompts.INTENT_SYSTEM.format(canary=deps.canary)
    messages = prompts.history_messages(conversation.exchanges, state["text"])
    intent = await deps.llm.structured(Intent, system, messages)
    catalog = await _catalog_names(deps) if intent.kind is IntentKind.RECOMMEND else None
    update = merge_with_history(
        intent, state["text"], conversation, state.get("budget_hint"), catalog
    )
    if catalog is not None:
        update["categories"] = list(catalog.categories)
        update["parents"] = catalog.parents
        update["brand_names"] = dict(catalog.brands)
    if intent.kind is IntentKind.REFUSE:
        update["refusal"] = RefusalReason.UNSUPPORTED
    return update
