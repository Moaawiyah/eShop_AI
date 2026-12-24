"""Deterministic synonym and category-alias lookup (SHOP-077, ADR-0023 option (a)).

Pure functions over `search_glossary_data`: no database, no model, no network, no user data.
Everything is bounded so a request cannot grow the query: at most `MAX_SYNONYMS_PER_TERM`
extra words per search word, at most `MAX_EXTRA_TERMS` per query, each at most
`MAX_SYNONYM_LENGTH` letters or digits. Words are lowercase `[a-z0-9]` only (checked at
import time), so they can never carry `tsquery` syntax.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.modules.catalog.search_glossary_data import (
    CATEGORY_ALIASES,
    GLOSSARY_VERSION,
    TERM_SYNONYMS,
)

__all__ = [
    "CATEGORY_ALIASES",
    "GLOSSARY_VERSION",
    "MAX_EXTRA_TERMS",
    "MAX_SYNONYMS_PER_TERM",
    "MAX_SYNONYM_LENGTH",
    "canonical_text",
    "has_phrase_alias",
    "is_category_word",
    "synonyms_for",
]

MAX_SYNONYMS_PER_TERM = 3
MAX_EXTRA_TERMS = 8
MAX_SYNONYM_LENGTH = 20
MAX_ALIAS_WORDS = 3
_WORD = re.compile(r"[0-9a-z]+")


def _singular(word: str) -> str:
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


_ALIASES: dict[tuple[str, ...], str] = {
    tuple(_singular(w) for w in _words(phrase)): slug.replace("-", " ")
    for phrase, slug in CATEGORY_ALIASES.items()
}


def _validate() -> None:
    """Fail at import time, never at query time, when the data is not safe to search with."""
    if max(len(key) for key in _ALIASES) > MAX_ALIAS_WORDS:
        raise ValueError("a category alias has too many words")
    for term, extras in TERM_SYNONYMS.items():
        if not _WORD.fullmatch(term) or len(extras) > MAX_SYNONYMS_PER_TERM:
            raise ValueError(f"invalid glossary entry: {term}")
        if not all(_WORD.fullmatch(e) and len(e) <= MAX_SYNONYM_LENGTH for e in extras):
            raise ValueError(f"synonyms of {term} must be short lowercase letters and digits")


_validate()
_ALIAS_WORDS = frozenset(key[0] for key in _ALIASES if len(key) == 1)


def is_category_word(word: str) -> bool:
    """True for a single word that names a product type in the glossary ("cellphone")."""
    return _singular(word.lower()) in _ALIAS_WORDS


def has_phrase_alias(text: str) -> bool:
    """True when the text holds a multi-word alias ("flash storage"): a deliberate phrase."""
    singular = [_singular(w) for w in _words(text)]
    return any(
        tuple(singular[i : i + size]) in _ALIASES
        for size in range(2, MAX_ALIAS_WORDS + 1)
        for i in range(len(singular) - size + 1)
    )


def canonical_text(text: str) -> str:
    """The text with category-alias phrases replaced by the category's own words.

    "gaming notebook under $900" -> "gaming laptops under 900". The longest alias wins at each
    position; words that are not aliases are kept, so the result still holds every word the
    shopper wrote except the replaced phrases."""
    words = _words(text)
    singular = [_singular(w) for w in words]
    out: list[str] = []
    index = 0
    while index < len(words):
        for size in range(min(MAX_ALIAS_WORDS, len(words) - index), 0, -1):
            canonical = _ALIASES.get(tuple(singular[index : index + size]))
            if canonical is not None:
                out.append(canonical)
                index += size
                break
        else:
            out.append(words[index])
            index += 1
    return " ".join(out)


def synonyms_for(terms: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """Extra search words for each term, aligned with `terms` (empty tuple when none).

    Words the query already contains are never added; the total is capped per query."""
    present = set(terms)
    budget = MAX_EXTRA_TERMS
    result: list[tuple[str, ...]] = []
    for term in terms:
        extras = TERM_SYNONYMS.get(term) or TERM_SYNONYMS.get(_singular(term), ())
        chosen = tuple(dict.fromkeys(e for e in extras if e not in present and e != term))
        chosen = chosen[: min(MAX_SYNONYMS_PER_TERM, budget)]
        budget -= len(chosen)
        result.append(chosen)
    return tuple(result)
