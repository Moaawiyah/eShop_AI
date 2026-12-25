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
MAX_PARTS = 12  # stretches of words matched against the catalog
MAX_WORDS = 24  # of one stretch
MAX_ITEM_WORDS = 6  # a longer unmatched stretch of a list is a sentence, not an item
_FILLER = frozenset({"n", "u"})  # "can u compare X n Y"
_LETTERED = re.compile(r"(\d+)[a-z]{1,2}")  # "14s"
_QUANTITY = re.compile(r"\d+(?:gb|tb|hz|w|inch|in)")  # a wish about a spec, not a name


class Kind(StrEnum):
    FOUND = "found"
    SEVERAL = "several"  # the words fit more than one product
    UNSURE = "unsure"  # a product is close, but other words may name a different one
    MISSING = "missing"
    UNPLACED = "unplaced"  # words of the request that no product could be given to


@dataclass(frozen=True, slots=True)
class Mention:
    kind: Kind
    label: str  # the shopper's words
    products: tuple[ProductName, ...] = ()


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
        or (index.has(w) and w.low not in EDGE | TALK | USES)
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


def _candidate(part: Part, index: NameIndex) -> tuple[int, int] | None:
    """The span of a stretch that is worth matching against the catalog, or None."""
    start, end = _core(part, index)
    core = part.words[start:end]
    refused = start > 0 and part.words[start - 1].low in ("no", "not")  # "no Apple please"
    if refused or all(_QUANTITY.fullmatch(w.low) or w.low in ("ram", "storage") for w in core):
        return None
    plain = all(w.generic or w.low in EDGE | TALK | USES for w in core)
    if not core or (plain and not any(w.capital for w in core)):
        return None
    return start, end


def _mention(part: Part, index: NameIndex, start: int, end: int) -> list[Mention]:
    core = part.words[start:end]
    label = _label(core)
    found = index.fitting(core)
    if len(found) == 1:
        product = found[0]
        stray = [w for w in part.words[max(start - 1, 0) : start] if not w.ordinary]
        maker = name_tokens(product.brand)[:1] == name_tokens(core[0].low)[:1]
        if stray and not maker and not stray[0].generic:  # "zorblatt aero"
            wider = f"{stray[0].text} {label}"
            return [Mention(Kind.UNSURE, wider, (product,))]
        return _matched(part, index, start, end, [(label, product)])
    if found:
        meaningful = part.slot or any(index.names(w) for w in core)
        return [Mention(Kind.SEVERAL, label, tuple(found))] if meaningful else []
    written = index.contained(core)
    if written:
        return _matched(part, index, start, end, [(p.name, p) for p in written])
    bare = [_without_letters(w) for w in core]
    if bare != list(core) and len(close := index.fitting(bare)) == 1:  # "Aero 14s"
        return [Mention(Kind.UNSURE, label, (close[0],))]
    if _looks_like_a_name(core, part, index):
        return [Mention(Kind.MISSING, label)]
    return []


def _label(words: Sequence[Word]) -> str:
    return " ".join(w.text for w in words)[:MAX_LABEL]


def _without_letters(word: Word) -> Word:
    number = _LETTERED.fullmatch(word.low)
    return Word(number[1], number[1], word.capital) if number else word


def _unclear(word: Word) -> bool:
    return not word.ordinary and word.low not in _FILLER


def _matched(
    part: Part, index: NameIndex, start: int, end: int, named: list[tuple[str, ProductName]]
) -> list[Mention]:
    """The named products, and the words attached to them that their names do not hold. A word
    that asks for a different product turns the match into a question."""
    words, products = part.words, [p for _, p in named]

    def odd(at: int) -> bool:
        word = words[at]
        if not _unclear(word) or index.held(word, products):
            return False
        return not word.generic or index.variant(word, follows=False)  # "NVMe" of a SATA drive

    inside = [i for i in range(start, end) if odd(i)]
    firsts: list[int] = list(inside)
    beyond: list[int] = []
    for step, at in ((1, end), (-1, start - 1)):  # the run right after and right before
        head = True
        while 0 <= at < len(words) and _unclear(words[at]) and not index.held(words[at], products):
            if odd(at):
                (firsts if head else beyond).append(at)
                head = False
            at += step
    extra_at = sorted({*firsts, *beyond})
    if not extra_at:
        return [Mention(Kind.FOUND, label, (p,)) for label, p in named]
    if len(named) == 1 and any(index.variant(words[i], follows=i >= end) for i in firsts):
        product = named[0][1]
        asked = _label(words[min(start, *extra_at) : max(end - 1, *extra_at) + 1])
        return [Mention(Kind.UNSURE, asked, (product,))]
    return [
        *(Mention(Kind.FOUND, label, (p,)) for label, p in named),
        Mention(Kind.UNPLACED, _label([words[i] for i in extra_at])),
    ]


def _item(part: Part) -> str | None:
    """What an unmatched item of a list says, or None for talk, a refusal or a quantity."""
    words = list(part.words)
    if any(w.low in ("no", "not") or _QUANTITY.fullmatch(w.low) for w in words):
        return None
    while words and not _unclear(words[0]):
        del words[0]
    while words and not _unclear(words[-1]):
        del words[-1]
    if len(words) > MAX_ITEM_WORDS or all(w.generic or not _unclear(w) for w in words):
        return None
    return _label(words)


@dataclass(frozen=True, slots=True)
class Reading:
    mentions: list[Mention]
    left_out: bool = False  # part of the message was not read, and the shopper is told


def _key(part: Part) -> tuple[tuple[str, ...], bool, bool]:
    return tuple(w.text for w in part.words), part.slot, part.comma


def read(message: str, index: NameIndex) -> Reading:
    """What the message names, in the order written. The work is bounded: repeated stretches are
    read once, at most `MAX_PARTS` are matched and `MAX_MENTIONS` reported."""
    found: dict[str, Mention] = {}
    matches: dict[tuple[tuple[str, ...], bool, bool], list[Mention]] = {}
    parts = compare_names.parts(message)
    matched, left_out = 0, False
    lists: list[list[Part]] = []  # stretches joined by "and", a comma, "vs" ...
    for part in parts:
        if part.joined and lists:
            lists[-1].append(part)
        else:
            lists.append([part])
    for part in parts:
        key = _key(part)
        if key not in matches:
            matches[key] = []
            span = _candidate(part, index)
            if span is not None and matched == MAX_PARTS:
                left_out = True
            elif span is not None:
                matched += 1
                start, end = span
                left_out = left_out or end - start > MAX_WORDS
                matches[key] = _mention(part, index, start, min(end, start + MAX_WORDS))
        for mention in matches[key]:
            if index.complete or mention.kind is not Kind.MISSING:
                found.setdefault(mention.label.lower(), mention)
    for items in lists:
        if len(items) < 2 or not any(matches.get(_key(p)) for p in items):
            continue
        for item in (_item(p) for p in items if not matches.get(_key(p))):
            if item:
                found.setdefault(item.lower(), Mention(Kind.UNPLACED, item))
    left_out = left_out or len(found) > MAX_MENTIONS
    return Reading(list(found.values())[:MAX_MENTIONS], left_out)
