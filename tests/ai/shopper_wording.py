"""What a reply says in words: reported limitations, "nothing fits" claims, admitted failures.

A need is reported when one clause names it together with a real limitation of the store or the
assistant. "No problem, here are ..." is not a limitation, and neither is a repeated wish.
"""

from __future__ import annotations

import re

# Friendly or boasting phrases that contain a negation but limit nothing.
FILLER = re.compile(
    r"\bno (?:problem|worries|doubt|trouble|need|wonder)\b|\bwithout (?:a )?doubt\b"
    r"|\bnot (?:only|just)\b|n['\u2019]t (?:just|only|worry|miss|go wrong)\b|\bcannot go wrong\b"
    r"|(?:n['\u2019]t|not) (?:find|get|be) (?:a |any |anything )?(?:better|beaten|beat)\b",
    re.I,
)
CLAUSE_END = re.compile(r"(?<=[.!?;])\s+|\n+|,?\s+(?:but|however|although|though)\b", re.I)
NEGATED = r"(?:\b(?:do|does|did|can|could|is|are|was|were|have|has|will|would)(?:n['\u2019]t| not)|\bcannot|\bcan['\u2019]t|\bwon['\u2019]t|\bunable to|\bnone (?:of|has|have|is|are)\b|\bneither\b|\bnever)"  # fmt: skip
ABLE = (
    r"(?:carry|carried|sell|sold|stock|stocked|have|offer|offered|list|listed|find|found|check|checked"
    r"|filter|verify|verified|confirm|confirmed|apply|applied|know|known|include|included|show|tell|see"
    r"|search|support|supported|available|record|recorded|compare|part of|in (?:our|the|this|my)"
    r"|(?:be )?both|be (?:checked|applied|verified|confirmed|compared|combined|met|true))"
)
LIMITATION = re.compile(
    rf"{NEGATED}(?:\W+\w+){{0,4}}?\W+{ABLE}\b|\bnot (?:something|{ABLE})\b"
    r"|\b(?:unavailable|unsupported|unknown|ignored|lacks?|lacking|skipped)\b|\bleft out\b"
    r"|(?<!not )\bmissing\b|\bno (?:information|data|details?|record|way)\b",
    re.I,
)
CLAIMS_NOTHING_FITS = re.compile(
    r"\bno\s+(?:\w+\s+){0,3}(?:match|matches|products?|results?|items?)\b|\bnothing\b|\bnone\b"
    r"|(?:\bcannot|\bnot|n['\u2019]t)\s+(?:find|have|carry|sell)\b",
    re.I,
)
SYSTEM = r"(?:search|catalog|system|service|lookup|store|server)"
ADMITS_FAILURE = re.compile(
    rf"\b{SYSTEM}\b(?:\W+\w+){{0,4}}?\W+(?:failed|unavailable|down|trouble|problems?|errors?|too long|timed out)\b"
    rf"|\b(?:trouble|problem|error|issue)(?:\s+\w+){{0,3}}\s+(?:{SYSTEM}|searching|reaching|loading)\b"
    rf"|(?:\bcannot|\bnot|n['\u2019]t|\bunable to)\s+(?:search|reach|load|complete)\b"
    r"|\bwent wrong\b|\btemporar|\btimed out\b",
    re.I,
)


def clauses(text: str) -> list[str]:
    return [FILLER.sub(" ", clause) for clause in CLAUSE_END.split(text)]


def states_limit(text: str) -> bool:
    return any(LIMITATION.search(c) or CLAIMS_NOTHING_FITS.search(c) for c in clauses(text))


def reports(text: str, terms: list[str]) -> bool:
    """One clause names one of the terms together with a limitation."""
    named = "(?:" + "|".join(re.escape(term) for term in terms) + r")(?:e?s)?\b"
    words = re.compile(rf"\b{named}", re.I)
    absent = re.compile(rf"\b(?:no|without)(?:\s+[\w-]+){{0,3}}?\s+{named}", re.I)
    return any(
        absent.search(c) or (words.search(c) and LIMITATION.search(c)) for c in clauses(text)
    )


def claims_nothing_fits(text: str) -> bool:
    return any(CLAIMS_NOTHING_FITS.search(c) for c in clauses(text))


def admits_failure(text: str) -> bool:
    return any(ADMITS_FAILURE.search(c) for c in clauses(text))
