"""The short answer to "up to, from, or any price?"."""

from __future__ import annotations

import re

_FILLER = re.compile(
    r"\b(?:it's|that's|that|it|is|i|mean|want|to|can|pay|spend|as|the|my|a|an|at|of course|course"
    r"|please|price|amount|sure|thanks|ok|okay|yes|definitely|just|would|be)\b|[.,!?]"
)
_SIDES = {
    "max": "most|max|maximum|upper limit|ceiling|limit|budget|under|below|less|up|no more than"
    "|not more than|or less",
    "min": "least|min|minimum|lower limit|over|above|more|from|starting|no less than|or more",
    "any": "any|anything|any one|either|doesn't matter|does not matter|don't care|no limit",
}


def answered_side(text: str) -> str | None:
    """ "max", "min" or "any" when the whole message answers "up to, from, or any price?"."""
    said = " ".join(_FILLER.sub(" ", text.strip()).split())
    return next((side for side, words in _SIDES.items() if re.fullmatch(words, said)), None)
