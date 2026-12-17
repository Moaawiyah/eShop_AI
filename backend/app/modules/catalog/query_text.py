"""Keyword query sanitizing (ADR-0011).

Terms are reduced to lowercase letters and digits before any query is built,
so user input never reaches `tsquery` syntax; both outputs are still passed to
SQL as bound parameters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.catalog.search_glossary import synonyms_for

MAX_QUERY_LENGTH = 100
MAX_TERMS = 8
MAX_TERM_LENGTH = 40
# A single letter matches most of the catalog by prefix and carries no trigram signal;
# single digits are kept because they distinguish model numbers (`Series 7`).
MIN_LETTER_TERM_LENGTH = 2
_NON_WORD = re.compile(r"[^0-9a-z]+")


@dataclass(frozen=True, slots=True)
class KeywordQuery:
    """`terms` are the shopper's words. `synonyms` (empty unless expansion was requested, see
    `parse_keywords`) holds, per term, glossary words that may stand for it (SHOP-077); they
    only widen the match: every rule on `terms` alone stays valid."""

    terms: tuple[str, ...]
    synonyms: tuple[tuple[str, ...], ...] = ()

    @property
    def tsquery(self) -> str:
        """All terms as prefixes: `vexel:* & strider:*` (stop words are dropped)."""
        return " & ".join(f"{term}:*" for term in self.terms)

    @property
    def any_tsquery(self) -> str:
        """Any term as a prefix: `vexel:* | strider:*` (candidates and ranking)."""
        return " | ".join(f"{term}:*" for term in self.terms)

    @property
    def expanded(self) -> bool:
        return any(self.synonyms)

    @property
    def expanded_tsquery(self) -> str:
        """Every term, or one of its synonyms, as a prefix: `(laptop:* | notebook:*) & 15:*`."""
        extras = self.synonyms or ((),) * len(self.terms)
        groups = [
            f"({' | '.join(f'{w}:*' for w in (term, *extra))})" if extra else f"{term}:*"
            for term, extra in zip(self.terms, extras, strict=True)
        ]
        return " & ".join(groups)

    @property
    def expanded_any_tsquery(self) -> str:
        """Any term or synonym as a prefix (candidates and ranking of expanded queries)."""
        words = [*self.terms, *(w for extra in self.synonyms for w in extra)]
        return " | ".join(f"{w}:*" for w in dict.fromkeys(words))

    @property
    def text(self) -> str:
        """Plain text for trigram word similarity (typo tolerance)."""
        return " ".join(self.terms)


def parse_keywords(raw: str, *, expand: bool = False) -> KeywordQuery | None:
    """Sanitized terms (single letters dropped), or `None` when none remain. With `expand`,
    glossary synonyms are attached (bounded, see `search_glossary`)."""
    words = _NON_WORD.split(raw.lower())
    terms = [
        t[:MAX_TERM_LENGTH]
        for t in words
        if t and (t.isdigit() or len(t) >= MIN_LETTER_TERM_LENGTH)
    ]
    unique = tuple(dict.fromkeys(terms))[:MAX_TERMS]
    if not unique:
        return None
    return KeywordQuery(unique, synonyms_for(unique) if expand else ())
