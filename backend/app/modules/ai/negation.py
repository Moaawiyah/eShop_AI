"""Whether a negation reverses a comparative ("not more than", "isn't over", "nothing under").

One rule for price limits, specification bounds and "cheaper" refinements (finding m6-02). Only
the clause the comparative is in counts. A negation reverses when nothing but linking words
stands between it and the comparative. It leaves it alone when it asks a question ("why not") or,
before a lower-bound comparative only, when it is spent on a thing ("without windows", "not too
heavy"). Anything else, and a double negation, is
UNCLEAR: the caller must ask or skip, never guess a direction.
"""

from __future__ import annotations

import re
from enum import Enum


class Polarity(Enum):
    PLAIN = "plain"
    NEGATED = "negated"
    UNCLEAR = "unclear"


_APOSTROPHE = r"(?:['`\u02bc]| ?\u0301)"  # NFKC turns a lone acute accent into a combining one
NEGATOR = re.compile(
    r"\b(?:anything but|except|exclud(?:e|es|ing)|skip|stay away from|rule out"
    r"|no|not|never|nothing|none|nobody|nope|neither|nor|without"
    r"|cannot|avoid(?:s|ing)?"
    rf"|refus(?:e|es|ing)|unwilling|hate to|\w+n{_APOSTROPHE}t"
    r"|(?:do|does|did|is|are|was|ai|wo|ca|would|should|could|must|need|have)nt)\b"
)
# a negation that asks a question or adds to something; it reverses nothing
NOT_A_NEGATION = re.compile(
    rf"\bwhy (?:not|don{_APOSTROPHE}?t|can{_APOSTROPHE}?t)\b|\bnot only\b"
    rf"|\b(?:is|are|do|ca|have)n{_APOSTROPHE}?t (?=there\b|you (?:guys )?"
    r"(?:have|got|sell|stock|carry)\b)"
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
    "are be been being was i me my we us you your them they to of for on at in with even ever "
    "really much way far bit little all want wanted need like would will should could can may "
    "might do does did have has go going gone went spend spending pay paying cost costing "
    "priced price pricing tag sell show give buy buying purchase look looking am rather than "
    "willing able afford away from option consider considering penny cent dollar amount total "
    "budget run come coming circumstances just let allow laptop notebook computer pc phone "
    "smartphone tablet monitor tv camera headphone earbud keyboard mouse speaker router ssd "
    "drive console charger machine device model product item screen display refresh rate "
    "weight weigh weighing size ram memory storage battery ".split()
)
_SPENT_ON_A_THING = re.compile(
    r" (?:from|by) |(?: (?:too|very|so|overly|that) )(?!(?:expensive|pricey|costly|much|high)\b)"
)
_STILL_ABOUT_PRICE = re.compile(r"\b(?:spend|spending|go|going|cost|costing|pay|paying|exceed)\b")
# a spent negation is harmless only before these: its plain reading is a maximum, never a minimum
_DOWNWARD = re.compile(r"less|under|below|lower|cheaper|smaller|lighter|shorter|<|=<|\u2264")
_TOO_DEAR = re.compile(r"\btoo (?:expensive|pricey|costly) $")
_LAST_WORD_NEGATES = re.compile(rf"(?:{NEGATOR.pattern})\W*$")


def _linking(word: str) -> bool:
    return word in LINKING or word.removesuffix("s") in LINKING


def _descriptive(negator: str, between: str) -> bool:
    """The negation describes a thing ("without windows", "not too heavy"), not the price."""
    if _STILL_ABOUT_PRICE.search(between):
        return False
    if negator == "without" or (negator == "no" and between.startswith(" with ")):
        return True
    return _SPENT_ON_A_THING.match(between) is not None


def polarity(text: str, cue_start: int) -> tuple[Polarity, int]:
    """How the comparative starting at `cue_start` is negated, and where the negation starts."""
    head = NOT_A_NEGATION.sub(lambda m: " " * len(m.group()), text[:cue_start])
    ends = [m.end() for m in BOUNDARY.finditer(text[:cue_start])]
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
        dear = not _DOWNWARD.match(text, cue_start) and _TOO_DEAR.search(segment)
        return (Polarity.UNCLEAR if dangling or dear else Polarity.PLAIN), cue_start
    negator, begins = found[0], start + found[0].start()
    if len(found) > 1:
        return Polarity.UNCLEAR, begins
    between = segment[negator.end() :]
    words = re.findall(r"[a-z]+|[^a-z\s'\"-]", between)
    if all(_linking(w) for w in words):
        return Polarity.NEGATED, begins
    if _DOWNWARD.match(text, cue_start) and _descriptive(negator.group(), between):
        return Polarity.PLAIN, cue_start
    return Polarity.UNCLEAR, begins
