"""What a reply says in words: reported limitations, "nothing fits" claims, admitted failures.

A need is reported when one clause names it together with a real limitation of the store or the
assistant. "No problem, here are ..." is not a limitation, and neither is a repeated wish.
"""

from __future__ import annotations

import re

# Friendly or boasting phrases that contain a negation but limit nothing.
FILLER = re.compile(
    r"\bno (?:problem|worries|doubt|trouble|need|wonder|hassle|fuss|stress|risk)\b"
    r"|\bwithout (?:a )?doubt\b|\bnot (?:only|just)\b|n['\u2019]t (?:just|only|worry|miss|go wrong)\b"
    r"|\bcannot go wrong\b|\black(?:s|ing)? (?:for )?nothing\b"
    r"|(?:n['\u2019]t|\bnot|\bnever|\bcannot) (?:\w+ )?(?:find|found|get|see|seen|be)"
    r" (?:a |any |anything )?(?:better|nicer|finer|greater|smarter|superior|beaten|beat|more \w+)\b",
    re.I,
)
CLAUSE_END = re.compile(r"(?<=[.!?;])\s+|\n+|,?\s+(?:but|however|although|though)\b", re.I)
NEGATED = r"(?:\b(?:do|does|did|can|could|is|are|was|were|have|has|will|would)(?:n['\u2019]t| not)|\bcannot|\bcan['\u2019]t|\bwon['\u2019]t|\bunable to|\bnone (?:of|has|have|is|are)\b|\bneither\b|\bnever)"  # fmt: skip
# What the store or the assistant does not know or do about a need ...
KNOW = (
    r"(?:list|listed|check|checked|filter|verify|verified|confirm|confirmed|apply|applied|know|known"
    r"|mention|mentioned|specify|specified|state|stated|track|tracked|cover|covered|record|recorded"
    r"|show|tell|see|search|support|supported|compare|sure|certain|promise|guarantee"
    r"|(?:have|include)(?:\s+\w+){0,3}\s+(?:data|information|details?)"
    r"|(?:be )?both|be (?:checked|applied|verified|confirmed|compared|combined|met|true))"
)
# ... and what it does not sell. This also says "nothing fits", so it can be false.
SELL = (
    r"(?:carry|carried|sell|sold|stock|stocked|have|offer|offered|find|found|include|included"
    r"|available|part of|in (?:our|the|this|my))"
)
UNCHECKED = re.compile(
    rf"{NEGATED}(?:\W+\w+){{0,4}}?\W+{KNOW}\b|\bnot (?:something|{KNOW})\b"
    r"|\b(?:unsupported|unknown|ignored|skipped)\b|\bleft out\b|(?<!not )\bmissing\b"
    r"|\bno (?:information|data|details?|record|way)\b",
    re.I,
)
NOT_SOLD = re.compile(
    rf"{NEGATED}(?:\W+\w+){{0,4}}?\W+{SELL}\b|\bnot {SELL}\b|\bunavailable\b|\black(?:s|ing)?\b",
    re.I,
)
CLAIMS_NOTHING_FITS = re.compile(
    r"\bno\s+(?:\w+\s+){0,3}(?:match|matches|products?|results?|items?)\b|\bnothing\b|\bnone\b"
    r"|\b(?:have|has|is|are) no\b|(?:\bcannot|\bnot|n['\u2019]t)\s+(?:find|have|carry|sell)\b",
    re.I,
)
SYSTEM = r"(?:search|catalog|system|service|lookup|server|request|something)"
TROUBLE = r"(?:trouble|problems?|errors?|issues?|outage)"
ADMITS_FAILURE = re.compile(
    rf"\b{SYSTEM}\b(?:\W+\w+){{0,4}}?\W+(?:failed|broke|unavailable|down|too long|timed out|{TROUBLE})\b"
    rf"|\b(?:{TROUBLE})(?:\s+\w+){{0,3}}\s+(?:{SYSTEM}|searching|reaching|loading)\b"
    rf"|(?:\bcannot|\bnot|n['\u2019]t|\bunable to)\s+(?:search|reach|load|complete|(?:get|fetch|retrieve)(?: \w+)? results)\b"
    rf"|\bwent wrong\b|\btemporary {TROUBLE}\b|\btimed out\b",
    re.I,
)


def clauses(text: str) -> list[str]:
    return [FILLER.sub(" ", clause) for clause in CLAUSE_END.split(text)]


def states_limit(text: str) -> bool:
    patterns = (UNCHECKED, NOT_SOLD, CLAIMS_NOTHING_FITS)
    return any(p.search(c) for c in clauses(text) for p in patterns)


def reports(text: str, terms: list[str], *, unchecked_only: bool = False) -> bool:
    """One clause names one of the terms together with a limitation. `unchecked_only`: the catalog
    has the data, so "we have no such product" is a claim that can be false, not a limitation."""
    named = "(?:" + "|".join(re.escape(term) for term in terms) + r")(?:e?s)?\b"
    words = re.compile(rf"\b{named}", re.I)
    absent = re.compile(
        rf"\b(?:no|without)\s+(?:[\w-]+\s+){{0,2}}?(?:(?:with|from|by|having)\s+(?:an?\s+|the\s+)?)?{named}",
        re.I,
    )
    named_in = [c for c in clauses(text) if words.search(c)]
    if any(UNCHECKED.search(c) for c in named_in):
        return True
    return not unchecked_only and any(NOT_SOLD.search(c) or absent.search(c) for c in named_in)


def asks_about(text: str, topics: list[str]) -> bool:
    """A question of the reply names one of the topics."""
    words = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, topics)) + r")(?:e?s)?(?!\w)", re.I)
    questions = (c for c in clauses(text) if c.rstrip().endswith("?"))
    return bool(topics) and any(words.search(q) for q in questions)


def claims_nothing_fits(text: str) -> bool:
    return any(CLAIMS_NOTHING_FITS.search(c) for c in clauses(text))


def admits_failure(text: str) -> bool:
    return any(ADMITS_FAILURE.search(c) for c in clauses(text))
