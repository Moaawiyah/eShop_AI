"""The strict reading needed for a minimum price, and the answer to "the most or the least?".

A wrong minimum shows only products over the shopper's budget, so a minimum is applied only when
every word outside the limits is one that cannot turn it round (an allow-list)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.modules.ai.leftovers import USES
from app.modules.ai.negation import FRAMES, LINKING
from app.modules.ai.wording import mask

KNOWN = (
    LINKING
    | USES
    | frozenset(
        "and or but so then also actually now please thanks thank hi hello hey ok okay fine good "  # noqa: SIM905
        "great i'm i'd i've ive find see get options some there here why range bracket upwards "
        "above higher up what new most least more less over under from minimum maximum laptops "
        "aren't only instead".split()
    )
)
# "do I need to pay over $900?" asks about the shop's prices; it states no wish
_MUST_ONE_PAY = re.compile(
    r"\b(?:do|does|did|am|is|are|will|would|must|should)\b[^.!?]{0,60}?"
    r"\b(?:(?:need|have|has|got) to|gonna|must)\b"
)
_ANSWERED_NO = re.compile(r"^(?:no|nope)\b[,.!]?")
_LEAD = r"(?:(?:it's|that's|it is|that is|i mean|as) )?(?:(?:the|at|my|a) )?"
_TAIL = r"(?: (?:price|amount|i (?:want to )?(?:spend|pay)|please))*[.!]?"
_MOST = re.compile(
    rf"{_LEAD}(?:most|max|maximum|upper limit|ceiling|limit|budget|under|below|less|up to){_TAIL}"
)
_LEAST = re.compile(
    rf"{_LEAD}(?:least|min|minimum|lower limit|over|above|more|starting price){_TAIL}"
)


def understood(text: str, spans: Iterable[tuple[int, int]]) -> bool:
    """Is every word outside the limits one the reader knows? `text` is prepared."""
    if _MUST_ONE_PAY.search(text):
        return False
    rest = FRAMES.sub(lambda m: " " * len(m.group()), mask(text, spans))
    rest = _ANSWERED_NO.sub(" ", rest.strip())
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", re.sub(r"\b\d\w*", " ", rest))
    return all(w in KNOWN or w.removesuffix("s") in KNOWN for w in words)


def answered_side(text: str) -> str | None:
    """ "max" or "min" when the whole message answers "the most or the least?"."""
    said = text.strip()
    if _MOST.fullmatch(said):
        return "max"
    return "min" if _LEAST.fullmatch(said) else None
