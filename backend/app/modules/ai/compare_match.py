"""Which catalog products a comparison names (FR-AI-005, FR-AI-007, finding m6-05).

Names are found among the words of the request, so talk around them ("thx", "today") is
ignored. A product is never taken on part of what names it, and "not found" is said only of
words that look like a product name: a number, a brand, a series of the catalog, or
capitals where a product is named. Otherwise the assistant asks, or says nothing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.modules.ai import compare_names
from app.modules.ai.compare_index import NameIndex, name_tokens
from app.modules.ai.compare_names import EDGE, TALK, Part, Word
from app.modules.ai.gateway import ProductName
from app.modules.ai.leftovers import USES

MAX_LABEL = 60
MAX_MENTIONS = 8
_QUANTITY = re.compile(r"\d+(?:gb|tb|hz|w|inch|in)")  # a wish about a spec, not a name


class Kind(StrEnum):
    FOUND = "found"
    SEVERAL = "several"  # the words fit more than one product
    UNSURE = "unsure"  # a product is close, but other words may name a different one
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class Mention:
    kind: Kind
    label: str  # the shopper's words
    products: tuple[ProductName, ...] = ()
    significant: bool = True  # worth reporting even when two products are already named


def _titled(words: Sequence[Word], at: int) -> bool:
    """One of two capitalised words in a row ("Old Model"), even if both are ordinary."""
    pair = [words[i] for i in (at - 1, at + 1) if 0 <= i < len(words)]
    word = words[at]
    return (
        word.text[:1].isupper()
        and word.low not in EDGE | TALK
        and any(w.text[:1].isupper() and w.low not in EDGE | TALK for w in pair)
    )


def _core(part: Part, index: NameIndex) -> tuple[int, int]:
    """The span from the first to the last word that can belong to a name."""
    keep = [
        i
        for i, w in enumerate(part.words)
        if w.digit
        or index.names(w)
        or (index.has(w, index.vocabulary) and w.low not in EDGE | TALK | USES)
        or (w.capital and not w.ordinary)
        or _titled(part.words, i)
    ]
    if not keep:
        return 0, 0
    start, end = keep[0], keep[-1] + 1
    if all(index.brand(w) for w in part.words[start:end]):  # "dell xps": the model follows
        while end < len(part.words) and not part.words[end].ordinary:
            end += 1
    return start, end


def _looks_like_a_name(core: Sequence[Word], part: Part, index: NameIndex) -> bool:
    if any(index.names(w) for w in core):
        return True
    if not part.slot:  # "I use Windows 11"
        return False
    if any(w.digit for w in core):  # "Zorblatt 9000", "rtx4090"; not "24 7" or "2 hours"
        return any(
            (w.digit and any(c.isalpha() for c in w.low) and len(w.low) > 3)
            or (not w.digit and not w.ordinary and w.capital)
            for w in core
        )
    capitals = sum(w.text[:1].isupper() for w in core)
    titled = len(core) > 1 and capitals > 1
    # a lone capitalised word after a comma may be a signature
    return titled or (not part.comma and any(w.capital and not w.ordinary for w in core))


def _mention(part: Part, index: NameIndex) -> list[Mention]:
    start, end = _core(part, index)
    core = part.words[start:end]
    refused = start > 0 and part.words[start - 1].low in ("no", "not")  # "no Apple please"
    if refused or all(_QUANTITY.fullmatch(w.low) or w.low in ("ram", "storage") for w in core):
        return []
    plain = all(w.generic or w.low in EDGE | TALK | USES for w in core)
    if not core or (plain and not any(w.capital for w in core)):
        return []
    label = " ".join(w.text for w in core)[:MAX_LABEL]
    significant = any(w.digit or w.capital or index.brand(w) for w in core)
    found = index.fitting(core)
    if len(found) == 1:
        product = found[0]
        stray = [w for w in part.words[max(start - 1, 0) : start] if not w.ordinary]
        maker = name_tokens(product.brand)[:1] == name_tokens(core[0].low)[:1]
        if stray and not maker and not stray[0].generic:  # "zorblatt aero"
            wider = f"{stray[0].text} {label}"
            return [Mention(Kind.UNSURE, wider, (product,))]
        return [Mention(Kind.FOUND, label, (product,))]
    if found:
        meaningful = part.slot or any(index.names(w) for w in core)
        return [Mention(Kind.SEVERAL, label, tuple(found), significant)] if meaningful else []
    written = index.contained(core)
    if written:
        return [Mention(Kind.FOUND, p.name, (p,)) for p in written]
    if _looks_like_a_name(core, part, index):
        return [Mention(Kind.MISSING, label)]
    if len(core) == 1 and core[0].digit and len(core[0].low) > 1:  # "Strider 15 and 17"
        return [Mention(Kind.UNSURE, label, significant=False)]
    return []


def read(message: str, index: NameIndex) -> list[Mention]:
    """What the message names, in the order written (at most `MAX_MENTIONS`)."""
    found: dict[str, Mention] = {}
    for part in compare_names.parts(message):
        for mention in _mention(part, index):
            found.setdefault(mention.label.lower(), mention)
        if len(found) >= MAX_MENTIONS:
            break
    return list(found.values())[:MAX_MENTIONS]
