"""How shoppers write a search, turned into the words of verified products (SHOP-128).

Used only by a catalog with genuine names (`type_words.py` writes the matching words into the
search text). The demo catalog's search is unchanged. Pure text rules; the result still goes
through `parse_keywords`, so nothing here reaches a query unsanitized.
"""

from __future__ import annotations

import re
from difflib import get_close_matches

from app.modules.catalog.type_words import TYPE_WORDS, WIFI

_SIZE = re.compile(
    r"\b(\d{1,3})(?:\.\d{1,2})?\s?-?\s?"
    r"(?:inch(?:es)?\b|in\b(?=\s+(?:tv|monitor|laptop|tablet)s?\b)|\"|\u2033)"
)
_SPELLINGS = {
    "mice": "mouse",
    "powerbank": "power bank",
    "powerbanks": "power bank",
    "earbud": "earbuds",
    "headphone": "headphones",
    "headfone": "headphones",
    "headfones": "headphones",
}
_WORD = re.compile(r"[a-z]+")
_VOCABULARY = sorted({w for words in TYPE_WORDS.values() for w in words.split() if len(w) >= 5})
_SIMILAR = 0.8


def shopper_words(raw: str) -> str:
    """ "55 inch tv" -> "55in tv", "WiFi7 router" -> "wifi7 router", "mice" -> "mouse"."""
    text = _SIZE.sub(r"\1in ", raw.lower())
    text = WIFI.sub(lambda m: f"wifi{m[1]}{m[2]}", text)
    return _WORD.sub(lambda m: _SPELLINGS.get(m[0], m[0]), text)


def corrected(text: str) -> str:
    """Mistyped product types put right ("labtop"). Only for a search that found nothing, so a
    maker's own word is never changed while it still finds something."""

    def closest(match: re.Match[str]) -> str:
        word = match[0]
        if len(word) < 5 or word in _VOCABULARY:
            return word
        return next(iter(get_close_matches(word, _VOCABULARY, 1, _SIMILAR)), word)

    return _WORD.sub(closest, text)
