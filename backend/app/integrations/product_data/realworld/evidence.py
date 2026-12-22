"""Does a quote really state a value? (FR-IMP-026)

A mechanical guard against transcription errors and invented values: the quoted source text must
contain the number, or the words, that the catalog stores. A unit conversion (1 TB stored as
1000 GB) or a yes/no fact cannot be matched word for word, so it needs a written `note`.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def numbers_in(text: str) -> set[Decimal]:
    """Every number of `text`; `7,450` reads as 7450 and also as 7.450 (European sheets)."""
    found: set[Decimal] = set()
    for match in NUMBER.findall(_plain(text)):
        for candidate in (match.replace(",", ""), match.replace(".", "").replace(",", ".")):
            try:
                found.add(Decimal(candidate).normalize())
            except InvalidOperation:
                continue
    return found


def quote_states(value: bool | Decimal | str, quote: str) -> bool:
    """True when `quote` contains the number, or every word, of `value` (never for a boolean)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        return value.normalize() in numbers_in(quote)
    text = THOUSANDS.sub("", _plain(quote))  # `3,840 x 2,160` states `3840 x 2160`
    return all(word in text for word in WORD.findall(_plain(value)))
