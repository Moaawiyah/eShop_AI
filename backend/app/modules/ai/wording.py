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
_DIGIT_WORD = "|".join(w for w, n in UNITS.items() if 0 < n < 10)
_GROUP = rf"(?:a|an|{_SMALL_WORD}|\d{{1,3}}(?:\.\d)?)(?:[ -](?:{_SMALL_WORD}))?"
_HALF = r"(?: and a half)?"
_NO_SCALE = r"\b(?![ -]?(?:hundred|thousand)\b)"
_REST = rf"(?:[ ,]+(?:and )?(?:{_SMALL_WORD})(?:[ -](?:{_SMALL_WORD}))?{_NO_SCALE})?"
_HUNDREDS = rf"{_HALF}[ -]?hundred\b{_HALF}{_REST}"
# after "thousand" only one to nine hundreds continue the amount: "one thousand and fifteen
# hundred" are two amounts
_AFTER_THOUSAND = rf"(?:[ ,]+(?:and )?(?:a|{_DIGIT_WORD}){_HUNDREDS}(?![ -]?thousand\b)|{_REST})"
BIG_AMOUNT = re.compile(
    rf"\b(?:{_GROUP}{_HALF}[ -]?thousand\b{_HALF}{_AFTER_THOUSAND}|{_GROUP}{_HUNDREDS})"
)
SCALES = {"hundred": 100, "thousand": 1000}
PLAIN_AMOUNT = re.compile(
    rf"\b(?P<lead>(?:{_SMALL_WORD})(?:[ -](?:{_SMALL_WORD}))?)"
    r"(?=[ -]?(?:dollars?|bucks|usd|grand|gb|gigs?|tb|terabytes?|inch|inches|ports?|cores?)\b)"
)
GRAND = re.compile(rf"\b(?P<lead>a|an|{_SMALL_WORD})(?P<half>{_HALF}) grand\b(?P<half2>{_HALF})")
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
    """The value of a spelled amount: "one thousand five hundred" -> "1500"."""
    total, current, scale = 0.0, 0.0, 0
    words = match.group().replace(" and a half", " half")
    for word in re.findall(r"[a-z]+|\d+(?:\.\d)?", words):
        if word == "hundred":
            current, scale = (current or 1) * 100, 100
        elif word == "thousand":
            total, current, scale = (current or 1) * 1000, 0.0, 1000
        elif word == "half":
            if scale:
                current += scale / 2
                scale = 0
            else:
                current += 0.5
        elif word != "and":
            current, scale = current + _number(word), 0
    return f"{total + current:g}"


def prepare(text: str) -> str:
    out = unicodedata.normalize("NFKC", text[:MAX_TEXT]).lower()
    for pattern, spelling in SPELLINGS:
        out = pattern.sub(spelling, out)
    out = GRAND.sub(
        lambda m: f"{_number(m['lead']) + (0.5 if m['half'] or m['half2'] else 0):g} grand", out
    )
    out = BIG_AMOUNT.sub(_big, out)
    return PLAIN_AMOUNT.sub(lambda m: f"{_number(m['lead']):g}", out)


def mask(text: str, spans: Iterable[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = MASK * (end - start)
    return "".join(chars)
