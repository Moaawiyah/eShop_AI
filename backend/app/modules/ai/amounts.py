"""The money amounts written in a message, before anything says what they limit."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.ai.intent import MAX_BUDGET_CENTS
from app.modules.ai.price_cues import COMPARATIVE, MAX_BEFORE

PHYSICAL_UNITS = (
    r"(?:gb|tb|mb|kb|hz|khz|mhz|ghz|mt/s|mb/s|mbps|mp|mah|wh|ms|dpi|ppi|kg|kgs|g|kilos?|lb|lbs"
    r"|oz|pounds?|cm|mm|m|km|in|inch|inches|ft|feet|hours?|hrs?|h|mins?|minutes?|seconds?|secs?|w"
    r"|watts?|v|volts?|(?<! )a|amps?|fps|nits|cores?|threads?"
    r"|ports?|nodes?|years?|days?|weeks?|months?"
    r"|people|persons?|stars?|reviews?|ratings?|units?|keys|%|\")"
)
UNIT_AFTER = re.compile(rf"[ -]?{PHYSICAL_UNITS}(?![a-z0-9])")
AMOUNT = re.compile(  # "under$900": a "$" may touch the word before it, a number may not
    r"(?:(?P<pre>(?:(?<![a-z0-9.,])us ?)?\$ ?|(?<![a-z0-9.,])usd ?)|(?<![a-z0-9.,]))"
    r"(?P<num>\d[\d.,]{0,14}(?<![.,]))(?P<scale> ?k\b| ?grand\b)?"
    r"(?P<post> ?(?:dollars?|bucks|usd)\b|\$)?(?P<ish>ish\b)?(?![a-z0-9])"
)
_THOUSANDS_GAP = re.compile(r" \d{3}\b")
NUMBER_FORMAT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?")


@dataclass(frozen=True, slots=True)
class Amount:
    match: re.Match[str]
    cents: int
    marked: bool  # carries a currency marker or "grand"


def _cued(before: str) -> bool:
    comparative = COMPARATIVE.search(before)
    return bool(MAX_BEFORE.search(before)) or bool(comparative and comparative["down"])


def amounts_in(text: str) -> tuple[list[Amount], bool]:
    """Readable amounts, and whether a money amount could not be read."""
    found: list[Amount] = []
    unreadable = False
    for match in AMOUNT.finditer(text):
        scale = (match["scale"] or "").strip()
        marked = bool(match["pre"] or match["post"]) or scale == "grand"
        if not marked and UNIT_AFTER.match(text, match.end()):
            continue
        raw = match["num"]
        if not NUMBER_FORMAT.fullmatch(raw) or _THOUSANDS_GAP.match(text, match.end("num")):
            unreadable = unreadable or marked or _cued(text[: match.start()][-40:])
            continue
        dollars, _, fraction = raw.replace(",", "").partition(".")
        cents = int(dollars) * 100 + int(fraction.ljust(2, "0")[:2] or 0)
        cents *= 1000 if scale else 1
        if not 0 < cents <= MAX_BUDGET_CENTS:
            unreadable = unreadable or marked
            continue
        found.append(Amount(match, cents, marked))
    return found, unreadable
