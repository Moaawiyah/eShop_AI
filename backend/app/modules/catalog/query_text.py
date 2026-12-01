"""Keyword query sanitizing (ADR-0011).

Terms are reduced to lowercase letters and digits before any query is built,
so user input never reaches `tsquery` syntax; both outputs are still passed to
SQL as bound parameters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_QUERY_LENGTH = 100
MAX_TERMS = 8
MAX_TERM_LENGTH = 40
# A single letter matches most of the catalog by prefix and carries no trigram signal;
# single digits are kept because they distinguish model numbers (`Series 7`).
MIN_LETTER_TERM_LENGTH = 2
_NON_WORD = re.compile(r"[^0-9a-z]+")


@dataclass(frozen=True, slots=True)
class KeywordQuery:
    terms: tuple[str, ...]

    @property
    def tsquery(self) -> str:
        """All terms as prefixes: `vexel:* & strider:*` (stop words are dropped)."""
        return " & ".join(f"{term}:*" for term in self.terms)

    @property
    def any_tsquery(self) -> str:
        """Any term as a prefix: `vexel:* | strider:*` (candidates and ranking)."""
        return " | ".join(f"{term}:*" for term in self.terms)

    @property
    def text(self) -> str:
        """Plain text for trigram word similarity (typo tolerance)."""
        return " ".join(self.terms)


def parse_keywords(raw: str) -> KeywordQuery | None:
    """Sanitized terms (single letters dropped), or `None` when none remain."""
    words = _NON_WORD.split(raw.lower())
    terms = [
        t[:MAX_TERM_LENGTH]
        for t in words
        if t and (t.isdigit() or len(t) >= MIN_LETTER_TERM_LENGTH)
    ]
    unique = tuple(dict.fromkeys(terms))[:MAX_TERMS]
    return KeywordQuery(unique) if unique else None
