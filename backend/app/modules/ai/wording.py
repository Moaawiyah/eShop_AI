"""The shopper's message in one normal form, and masking of the parts already understood.

`prepare` lowercases, writes spelled amounts as digits ("two hundred" -> "200") and unifies a few
spellings. After it every step keeps the length of the text: what a parser understood is blanked
with `MASK`, so the next parser and the "not applied" report see only what is left.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

MAX_TEXT = 4000  # the configured message limit is far lower; this bounds the parsers
MASK = "|"

UNITS = {
    w: n
    for n, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "  # noqa: SIM905
        "fifteen sixteen seventeen eighteen nineteen".split()
    )
}
TENS = {
    w: n * 10
    for n, w in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),  # noqa: SIM905
        start=2,
    )
}
SMALL = {**UNITS, **TENS}
_SMALL_WORD = "|".join(sorted(SMALL, key=len, reverse=True))
_GROUP = rf"(?:a|an|{_SMALL_WORD}|\d{{1,3}}(?:\.\d)?)"
_HALF = r"(?: and a half)?"
BIG_AMOUNT = re.compile(
    rf"\b(?P<lead>{_GROUP}(?:[ -](?:{_SMALL_WORD}))?)(?P<half>{_HALF})[ -]?"
    rf"(?P<scale>hundred|thousand)\b(?P<half2>{_HALF})"
    rf"(?:[ ,]+(?:and )?(?P<rest>(?:{_SMALL_WORD})(?:[ -](?:{_SMALL_WORD}))?)\b)?"
)
PLAIN_AMOUNT = re.compile(
    rf"\b(?P<lead>(?:{_SMALL_WORD})(?:[ -](?:{_SMALL_WORD}))?)"
    r"(?=[ -]?(?:dollars?|bucks|usd|grand|gb|gigs?|tb|terabytes?|inch|inches|ports?|cores?)\b)"
)
GRAND = re.compile(rf"\b(?:a|an|one)(?P<half>{_HALF}) grand\b")
SPELLINGS = (
    (re.compile(r"\bwi[ -]fi\b"), "wifi"),
    (re.compile(r"\bgigs?\b|\bgigabytes?\b"), "gb"),
    (re.compile(r"\bterabytes?\b"), "tb"),
    (re.compile(r"[\u2018\u2019]"), "'"),
)


def _number(words: str) -> float:
    if words in ("a", "an"):
        return 1
    if words[0].isdigit():
        return float(words)
    return sum(SMALL[w] for w in re.split(r"[ -]", words))


def _big(match: re.Match[str]) -> str:
    half = 0.5 if match["half"] or match["half2"] else 0
    scale = 100 if match["scale"] == "hundred" else 1000
    rest = _number(match["rest"]) if match["rest"] else 0
    return f"{(_number(match['lead']) + half) * scale + rest:g}"


def prepare(text: str) -> str:
    out = unicodedata.normalize("NFKC", text[:MAX_TEXT]).lower()
    for pattern, spelling in SPELLINGS:
        out = pattern.sub(spelling, out)
    out = GRAND.sub(lambda m: "1.5 grand" if m["half"] else "1 grand", out)
    out = BIG_AMOUNT.sub(_big, out)
    return PLAIN_AMOUNT.sub(lambda m: f"{_number(m['lead']):g}", out)


def mask(text: str, spans: Iterable[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = MASK * (end - start)
    return "".join(chars)
