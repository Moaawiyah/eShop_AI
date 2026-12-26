"""Whether the words around a brand rule it out.

A negation that can be read ("not X", "leave out X") excludes the brand. A negative word in the
same clause that cannot be read ("I doubt X would do") makes the brand unsure: the assistant then
asks instead of filtering for it.
"""

from __future__ import annotations

import re
from enum import Enum


class Stance(Enum):
    WANTED = "wanted"
    OUT = "out"
    UNSURE = "unsure"


_CUE = (
    r"(?<!\bwhy )(?:not|no more|no|non|never|nothing|none|without|except|excluding|exclude|avoid"
    r"|skip|hate|dislike|other than|anything but|apart from|aside from|besides|instead of"
    r"|leave out|leaving out|leave off|rule out|ruling out|done with|tired of|sick of|enough of"
    r"|stay away from|steer clear of|forget|ditch|drop|remove|can't stand|don't|do not|aren't"
    r"|isn't|dont|rather not|pass on|passing on|i'm over|i am over)"
)
# words that may stand between a negation and the brand it rules out
_BETWEEN = (
    r"(?:like|want|wanted|buy|get|have|having|show|see|consider|me|a|an|the|any|anything|one|ones"
    r"|made|from|by|of|brand|brands|products?|stuff|interested|in|into|keen|on|fan of|a fan"
    r"|trust|really|include|including"
    r"|that|those|another|more|or|nor|and|either)"
)
NEGATED_AFTER = re.compile(
    r" (?:is|are)? ?(?:not|no good|out|excluded|off the table)\b|[ -]free\b| no thanks\b"
    r"| can go\b(?! (?:up|to|with)\b)"
)
# "... and want a X": a plain wish after the negative part, unless the clause hedges it
WISH_BEFORE = re.compile(
    r"\b(?:(?:and|so|then) (?:i )?(?:(?:now|really|just) )?(?:want|need|get|buy)|i (?:want|need))"
    r"(?: to (?:get|buy))?(?: me)? (?:(?:a|an|the|some) )?$"
)
HEDGE = re.compile(
    r"\b(?:think|doubt|sure|say|saying|not that|last thing|know|believe"
    r"|if|whether|why|way|would|never|nobody|longer)\b"
)
# "not Y, X please": after a comma a brand followed by a wish is a correction, not a list
WISH_AFTER = re.compile(
    r"(?:'s)?(?: (?:one|ones|laptops?|phones?))? (?:please|instead|is|are|would|will|should|works?"
    r"|looks?|sounds?|preferred|only|if)\b"
)
# negative words that do not turn a brand down
BENIGN = re.compile(
    r"\bwhy (?:not|don't \w+)|\bdon't (?:you|mind)\b|\bdo(?:es)? not (?:you|mind)\b"
    r"|\b(?:would not|wouldn't|do not|don't|not) mind\b|\b(?:can't|cannot) wait\b"
    r"|\bnothing against\b|\bno (?:problem|rush|hurry|worries|preference)\b|\bnot (?:only|just"
    r"|sure)\b|\bif not\b|\bcan't go wrong\b|\bno (?:budget|price) limit\b"
)
NEGATIVE = re.compile(
    r"\b(?:no|not|never|nothing|none|nor|last thing|without"
    r"|except|avoid|hate|dislike|doubt|against|stop"
    r"|cannot|can't|won't|don't|doesn't|isn't|aren't|wouldn't|shouldn't|leave|left|drop|remove"
    r"|forget|skip|pass on|passing|rather than|instead of|bad|worst|terrible|awful|broke|broken"
    r"|returned)\b"
)
NEGATIVE_AFTER = re.compile(
    r"(?: (?:one|ones|laptops?|phones?|products?))? (?:isn't|aren't|is not|are not|doesn't|don't"
    r"|won't|wouldn't|broke|is bad|are bad)\b"
)
CLAUSE = re.compile(r"[,.;:!?|()]| (?:but|though|however|just) ")
REACH = 80  # characters of the clause that are read


def stance(before: str, after: str, names: str) -> Stance:
    """`names` is an alternation of every brand phrase; "no X or Y" rules both out."""
    if NEGATED_AFTER.match(after):
        return Stance.OUT
    head = before[-REACH:]
    # a comma only continues a list of brands: "no, show me X" and "not Y, a X" do not rule out X
    comma = rf"(?: *,(?= *(?:(?:{names})\b|(?:or|nor|and)\b|$)))"
    between = rf"(?: +(?:{_BETWEEN}|(?:{names}){comma}?))*"
    if re.search(rf"\b{_CUE}{between} +$", head) and not (
        head.rstrip().endswith(",") and WISH_AFTER.match(after)
    ):
        return Stance.OUT
    clause = CLAUSE.split(head)[-1]
    if re.search(r"\b(?:from|by) $", clause):  # "without a fan, from X"
        return Stance.WANTED
    clause = BENIGN.sub(" ", clause)
    if WISH_BEFORE.search(clause) and not HEDGE.search(clause):
        return Stance.WANTED
    if NEGATIVE.search(clause) or NEGATIVE_AFTER.match(after):
        return Stance.UNSURE
    return Stance.WANTED
