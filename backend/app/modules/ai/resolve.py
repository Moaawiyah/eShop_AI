"""Turns a model proposal into a checked search request (ADR-0022: the model proposes, code
verifies). Budgets and attribute hints are read from the shopper's own words; categories,
brands and attribute keys must exist; follow-up phrases use the stored conversation state.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from functools import lru_cache
from itertools import islice

from app.modules.ai import spec_numbers
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.negation import Polarity, polarity
from app.modules.ai.state import ShownRef
from app.modules.ai.wording import prepare
from app.modules.catalog import search_glossary

_SIZE = r"(?<![\d.,])(\d{1,3}(?:\.\d)?) ?(tb|gb)\+?"
_RAM_NOUN = r"(?:ram|memory)"
_STORAGE_NOUN = r"(?:ssd|storage|hdd|nvme|disk|drive)"
RAM = re.compile(rf"{_SIZE}(?: of)? {_RAM_NOUN}\b|\b{_RAM_NOUN}(?: of)?(?: at least)? {_SIZE}")
STORAGE = re.compile(
    rf"{_SIZE}(?: of)? {_STORAGE_NOUN}\b|\b{_STORAGE_NOUN}(?: of)?(?: at least)? {_SIZE}"
)
CHEAPER = re.compile(
    r"\b(?:cheaper|less expensive|lower (?:price|budget)|more affordable)\b"
    r"(?! than (?:\$|usd|\d))",  # "cheaper than $900" is a budget, not "cheaper than before"
    re.IGNORECASE,
)
CHEAPEST = re.compile(r"\b(?:cheapest|lowest[ -]priced?|least expensive)\b", re.IGNORECASE)
MORE_RAM = re.compile(r"\bmore (?:ram|memory)\b", re.IGNORECASE)
MORE_STORAGE = re.compile(r"\bmore storage\b", re.IGNORECASE)
RAM_STEPS = (4, 8, 16, 32, 64, 128)
STORAGE_STEPS = (128, 256, 512, 1000, 2000, 4000)
TYPICAL_FLOOR = {"ram_gb": 8, "storage_gb": 256}  # "more RAM" without a previous size
ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "sixth": 5}
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "2": 2, "3": 3, "4": 4}
FILLER = frozenset(  # request words that carry no search signal
    {
        *("the", "and", "for", "with", "under", "over", "than", "that", "this", "need", "want"),
        *("show", "find", "some", "good", "best", "cheap", "budget", "please", "looking"),
        *("something", "recommend", "suggest", "compare", "what", "which", "have", "are"),
        *("can", "you"),
    }
)
ALL_REF = re.compile(r"\b(?:all|both|these|those|them|each)\b", re.IGNORECASE)


def attribute_hints(text: str) -> list[AttributeConstraint]:
    """Mandatory attribute filters the shopper wrote explicitly (RAM and storage sizes)."""
    hints: list[AttributeConstraint] = []
    normal = prepare(text)
    for pattern, key in ((RAM, "ram_gb"), (STORAGE, "storage_gb")):
        found = pattern.search(normal)
        # a negated or unclear size is left to the specification bounds, which read the direction
        plain = found is not None and polarity(normal, found.start())[0] is Polarity.PLAIN
        if found and plain and not spec_numbers.SIZE_REJECTED.match(normal, found.end()):
            number, unit = [g for g in found.groups() if g is not None]
            size = float(number) * (1000 if unit == "tb" else 1)
            hints.append(AttributeConstraint(key=key, minimum=size))
    return hints


def wants_cheaper(text: str) -> bool:
    """A request for cheaper ones; "nothing cheaper" or an unclear negation is not one."""
    lowered = text.lower()
    return any(polarity(lowered, m.start())[0] is Polarity.PLAIN for m in CHEAPER.finditer(lowered))


def raise_minimum(text: str, previous: Iterable[AttributeConstraint]) -> list[AttributeConstraint]:
    """ "More RAM" / "more storage": the next standard size above the previous minimum."""
    known = {a.key: a for a in previous}
    result: list[AttributeConstraint] = []
    for pattern, key, steps in (
        (MORE_RAM, "ram_gb", RAM_STEPS),
        (MORE_STORAGE, "storage_gb", STORAGE_STEPS),
    ):
        if pattern.search(text):
            floor = (known[key].minimum or 0) if key in known else TYPICAL_FLOOR[key]
            nxt = next((s for s in steps if s > floor), steps[-1])
            result.append(AttributeConstraint(key=key, minimum=float(nxt)))
    return result


def merge_attributes(
    *groups: Iterable[AttributeConstraint], limit: int | None = 3
) -> list[AttributeConstraint]:
    """Later groups replace earlier constraints with the same key; at most `limit` remain."""
    merged: dict[str, AttributeConstraint] = {}
    for group in groups:
        for attribute in group:
            merged[attribute.key] = attribute
    return list(merged.values())[:limit]


def tokens(text: str) -> set[str]:
    return {
        t[:-1] if t.endswith("s") and len(t) > 3 else t
        for t in re.findall(r"[a-z0-9]+", text.lower())
    }


def infer_category(text: str, categories: Collection[tuple[str, str]]) -> str | None:
    """The most specific category whose slug words all appear in the text ("gaming laptop"
    -> gaming-laptops); `categories` are (slug, name) pairs from the live catalog.

    Glossary aliases ("cellphone", "gaming notebook"; SHOP-077) fill in when the shopper's own
    words name no category, and a multi-word alias phrase ("flash storage") wins over a
    broader literal match; a single-word alias never overrides a category the shopper named."""
    literal = category_from_words(tokens(text), categories)
    if literal is not None and not search_glossary.has_phrase_alias(text):
        return literal
    aliased = category_from_words(tokens(search_glossary.canonical_text(text)), categories)
    return aliased or literal


CONTEXT = re.compile(
    r"\b(?:for|to|with|without|that|which|who|under|within|in|on|at|by|from|because|so|if|when"
    r"|while)\b|[,;]",
    re.IGNORECASE,
)


MAX_PARTS = 80


def head_category(text: str, categories: Collection[tuple[str, str]]) -> str | None:
    """The category of the product the shopper asks for: the first part of the sentence, split
    at context words ("for", "to", "with", "that"...), that names one. "a wall charger to power
    my laptop" -> chargers, not laptops (the thing to be charged is context)."""
    parts = (p for p in dict.fromkeys(CONTEXT.split(text)) if any(c.isalpha() for c in p))
    for part in islice(parts, MAX_PARTS):  # the product asked for is named early
        if (category := infer_category(part, categories)) is not None:
            return category
    return None


def lineage(slug: str, parents: Mapping[str, str | None]) -> list[str]:
    """The category and its ancestors."""
    chain = [slug]
    while (parent := parents.get(chain[-1])) is not None and parent not in chain:
        chain.append(parent)
    return chain


def choose_category(
    proposed: str | None, head: str | None, parents: Mapping[str, str | None]
) -> str | None:
    """The proposed category (model or earlier turn) unless the text's head noun names a
    different one. Related categories keep the more specific one; unrelated ones take the head
    noun, because code verifies what a model proposes (ADR-0022)."""
    if head is None or head == proposed:
        return proposed
    if proposed is None:
        return head

    if head in lineage(proposed, parents):  # the proposal is already more specific
        return proposed
    return head


@lru_cache(maxsize=256)
def _category_tokens(slug: str, name: str) -> tuple[frozenset[str], frozenset[str]]:
    return frozenset(tokens(slug.replace("-", " "))), frozenset(tokens(name))


def category_from_words(words: set[str], categories: Collection[tuple[str, str]]) -> str | None:
    best: tuple[int, str] | None = None
    for slug, name in categories:
        slug_parts, name_parts = _category_tokens(slug, name)
        parts = slug_parts | name_parts
        if slug_parts and slug_parts <= words and (best is None or len(slug_parts) > best[0]):
            best = (len(slug_parts), slug)
        elif name_parts and name_parts <= words and (best is None or len(parts) > best[0]):
            best = (len(name_parts), slug)
    return best[1] if best else None


def referenced(text: str, shown: list[ShownRef]) -> list[ShownRef]:
    """Products from the previous answer the text points at ("the first two", "both")."""
    lowered = text.lower()
    chosen: list[int] = []
    for word, index in ORDINALS.items():
        if re.search(rf"\b{word}\b", lowered):
            chosen.append(index)
    count = next(
        (n for w, n in NUMBER_WORDS.items() if re.search(rf"\b(?:first|top) {w}\b", lowered)), 0
    )
    if count:
        chosen = list(range(count))
    elif not chosen and ALL_REF.search(lowered):
        chosen = list(range(len(shown)))
    return [shown[i] for i in dict.fromkeys(chosen) if i < len(shown)]
