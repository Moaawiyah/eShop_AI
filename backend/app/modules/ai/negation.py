"""Whether a negation reverses a comparative ("not more than", "isn't over", "nothing under").

One rule for price limits, specification bounds and "cheaper" refinements (finding m6-02). Only
the clause the comparative is in counts, and only its last `WINDOW` characters, so the work per
comparative is constant.

* A polite negative question is a request ("can't you show me ...", "is there nothing ...").
* A negation (or a removal verb) with only linking words before the comparative reverses it.
* Before an upper bound a maximum ("under"), a negation spent on another word leaves it alone
  ("no Apple under $900"): the plain reading is the harmless one.
* Anything else, and a double negation, is UNCLEAR: the caller asks or skips, never guesses.
"""

from __future__ import annotations

import re
from enum import Enum


class Polarity(Enum):
    PLAIN = "plain"
    NEGATED = "negated"
    UNCLEAR = "unclear"


WINDOW = 200
_APOSTROPHE = r"(?:['`\u02bc]| ?\u0301)?"  # NFKC turns a lone acute accent into a combining one
NEGATOR = re.compile(
    r"\b(?:no|not|never|nothing|none|nobody|nope|neither|nor|without|cannot"
    r"|\w+n(?:['`\u02bc]| ?\u0301)t|(?:do|does|did|is|are|was|ai|wo|ca|would|should|could|must"
    r"|need|have|has)nt"
    # removal: "hide anything over", "keep it from going over"
    r"|hide|filter(?:ing)? out|remove|ignore|leave out|forget|skip|exclud(?:e|es|ing)|drop"
    r"|rule out|stay away from|away from|done with|avoid(?:s|ing)?|except|anything but"
    r"|stop at|stop (?:showing|giving|suggesting|recommending)|pass on"
    r"|keep (?:it|them|that) from|refus(?:e|es|ing)|unwilling|hate to)\b"
)
_QUESTION_WORD = rf"(?:ca|could|wo|would|is|are|do|does|have|has)n{_APOSTROPHE}t"
# negative in form only; blanked (same length) before negations are looked for
FRAMES = re.compile(
    rf"\bwhy (?:not|don{_APOSTROPHE}t|can{_APOSTROPHE}t)\b|\bnot only\b"
    rf"|\b{_QUESTION_WORD} (?=(?:you|there|anything)\b)"
    r"|(?<=\bis there )(?:(?:really|honestly) )?nothing\b"
    r"|(?<=\bare there )(?:(?:really|honestly) )?nothing\b"
    r"|(?<=\bdo you have )nothing\b|(?<=\bhave you got )nothing\b"
)
# A comparative starts its own clause after these; "and"/"or" do not end a negation's reach.
BOUNDARY = re.compile(
    r"[.,;!?|:()\n\u2014]| - |(?=\bnor\b)"
    r"|\b(?:(?<!anything )but|however|though|although|because|yet)\b"
)
_COMPARATIVE = (
    r"(?:more|less|over|above|under|below|higher|lower|greater|cheaper|pricier|dearer|costlier"
    r"|bigger|smaller|larger|lighter|shorter|longer|faster|exceed\w*|beyond|past|at least|up to"
    r"|max\w*|[<>\u2264\u2265]=?)"
)
# "no less than 16gb": the negation before it belongs to that number, not to what follows
SPENT = re.compile(rf"{_COMPARATIVE}[^0-9]{{0,14}}\d[\d.,]*\+?(?: ?(?:gb|tb|hz|kg|lbs?|inch))?")
LINKING = frozenset(
    "a an the any anything something everything one thing stuff it its that this which who is "  # noqa: SIM905
    "are be been being was i im me my we us you your them they to of for on at in with even ever "
    "really much way far bit little all want wanted wanna need like would will should could can "
    "may might do does did have has got go goes going gone went spend spending pay paying cost "
    "costing priced price pricing tag sell show give buy buying purchase look looking am rather "
    "than willing able afford option consider considering penny cent dollar amount total budget "
    "run come coming circumstances just about let allow make sure laptop notebook computer pc "
    "phone smartphone tablet monitor tv camera headphone earbud keyboard mouse speaker router "
    "ssd drive console charger machine device model product item screen display refresh rate "
    "weight weigh weighing size ram memory storage battery interested interest keen after bother "
    "done point showing away from i'm i'd i've we're wish there's ".split()
)
_PRICE_WORD = re.compile(r"\b(?:cheap|cheaply|inexpensive|expensive|pricey|costly)\b")
# the comparatives whose plain reading is a maximum (or a lighter, smaller product)
_DOWNWARD = re.compile(r"less|under|below|lower|cheap|smaller|lighter|shorter|sub|<|=<|\u2264")
_LAST_WORD_NEGATES = re.compile(rf"(?:{NEGATOR.pattern})\W*$")


def _linking(word: str) -> bool:
    return word in LINKING or word.removesuffix("s") in LINKING


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group())


def polarity(text: str, cue_start: int) -> tuple[Polarity, int]:
    """How the comparative starting at `cue_start` is negated, and where the negation starts."""
    base = max(0, cue_start - WINDOW)
    head = FRAMES.sub(_blank, text[base:cue_start])
    ends = [m.end() for m in BOUNDARY.finditer(head)]
    start = ends[-1] if ends else 0
    spent = [m for m in SPENT.finditer(head, start) if not head[m.end() :].startswith(" or")]
    start = spent[-1].end() if spent else start
    segment = head[start:]
    found = list(NEGATOR.finditer(segment))
    if not found:
        # "nothing, and I mean nothing, over $900": the clause before ends in a negation
        before = head[:start].rstrip(" ,")
        answer = before.strip(" .!") in ("no", "nope")  # "No, under $500" replies to a question
        dangling = not segment.strip() and not answer and _LAST_WORD_NEGATES.search(before)
        return (Polarity.UNCLEAR if dangling else Polarity.PLAIN), cue_start
    last = found[-1]
    between = segment[last.end() :]
    words = re.findall(r"[a-z]+(?:'[a-z]+)?|[^a-z0-9\s'\"$-]", between)
    spent_on_a_word = not all(_linking(w) for w in words)
    negated_at = base + start + found[0].start()
    if spent_on_a_word:
        if _DOWNWARD.match(text, cue_start) and not _PRICE_WORD.search(between):
            return Polarity.PLAIN, cue_start
        return Polarity.UNCLEAR, negated_at
    if len(found) > 1:
        return Polarity.UNCLEAR, negated_at
    return Polarity.NEGATED, negated_at
