"""Keyword sanitizing (ADR-0011): user input never reaches tsquery syntax."""

from __future__ import annotations

import pytest

from app.modules.catalog.query_text import MAX_TERM_LENGTH, MAX_TERMS, parse_keywords


def test_terms_are_lowercase_alphanumeric_prefix_queries() -> None:
    query = parse_keywords("  Vexel STRIDER-15  ")
    assert query is not None
    assert query.terms == ("vexel", "strider", "15")
    assert query.tsquery == "vexel:* & strider:* & 15:*"
    assert query.any_tsquery == "vexel:* | strider:* | 15:*"
    assert query.text == "vexel strider 15"


@pytest.mark.parametrize(
    "raw",
    ["x' OR '1'='1", "ab & cd | !ef", "foo:* <-> bar", "'); DROP TABLE products;--", "(ab|cd)&!ef"],
)
def test_operators_and_quotes_are_removed(raw: str) -> None:
    query = parse_keywords(raw)
    assert query is not None
    assert all(term.isalnum() for term in query.terms)
    assert set(query.tsquery + query.any_tsquery) <= set(
        "abcdefghijklmnopqrstuvwxyz0123456789:*&| "
    )


@pytest.mark.parametrize("raw", ["", "   ", "!!!", "-- ; '", "ü", "a", "a e i o u"])
def test_nothing_searchable_returns_none(raw: str) -> None:
    assert parse_keywords(raw) is None


def test_single_letters_are_ignored_but_digits_kept() -> None:
    query = parse_keywords("Vexel 5 x 15")
    assert query is not None
    assert query.terms == ("vexel", "5", "15")


def test_terms_are_deduplicated_and_limited() -> None:
    query = parse_keywords("aa bb aa cc dd ee ff gg hh ii jj " + "z" * 100)
    assert query is not None
    assert query.terms == ("aa", "bb", "cc", "dd", "ee", "ff", "gg", "hh")
    assert len(query.terms) == MAX_TERMS
    long_query = parse_keywords("y" * 100)
    assert long_query is not None
    assert long_query.terms == ("y" * MAX_TERM_LENGTH,)
