"""The search glossary (SHOP-077): safe data, bounded expansion, deterministic lookups."""

from __future__ import annotations

import re

import pytest

from app.modules.catalog import search_glossary as glossary
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.query_text import MAX_TERMS, parse_keywords
from app.modules.catalog.search_glossary_data import (
    CATEGORY_ALIASES,
    GLOSSARY_VERSION,
    TERM_SYNONYMS,
)

SAFE_WORD = re.compile(r"[0-9a-z]+")


def test_the_glossary_is_versioned() -> None:
    assert GLOSSARY_VERSION == glossary.GLOSSARY_VERSION == "search-glossary-2"


def test_every_alias_points_to_a_real_demo_category() -> None:
    slugs = {c.slug for c in load_demo_dataset().categories}
    assert set(CATEGORY_ALIASES.values()) <= slugs


def test_synonyms_are_short_lowercase_words_within_the_bounds() -> None:
    for term, extras in TERM_SYNONYMS.items():
        assert SAFE_WORD.fullmatch(term), term
        assert 1 <= len(extras) <= glossary.MAX_SYNONYMS_PER_TERM, term
        assert all(SAFE_WORD.fullmatch(e) and len(e) <= glossary.MAX_SYNONYM_LENGTH for e in extras)
        assert term not in extras


def test_the_glossary_holds_no_brand_or_product_names() -> None:
    """Derived from category and product-type vocabulary only; never a brand or a SKU."""
    brands = {p.brand.lower() for p in load_demo_dataset().products}
    words = {w for phrase in CATEGORY_ALIASES for w in phrase.split()}
    words |= set(TERM_SYNONYMS) | {e for extras in TERM_SYNONYMS.values() for e in extras}
    assert not words & {w for brand in brands for w in brand.split()}


def test_synonyms_are_added_in_term_order_without_repeating_query_words() -> None:
    assert glossary.synonyms_for(("notebook", "15")) == (("laptop", "ultrabook"), ())
    assert glossary.synonyms_for(("notebook", "laptop")) == (("ultrabook",), ())
    assert glossary.synonyms_for(("zzz",)) == ((),)
    assert glossary.synonyms_for(("notebooks",)) == (("laptop", "ultrabook"),)  # plural


def test_expansion_is_bounded_per_term_and_per_query() -> None:
    terms = tuple(t for t, e in TERM_SYNONYMS.items() if len(e) >= 2)[:MAX_TERMS]
    extras = glossary.synonyms_for(terms)
    assert len(extras) == len(terms)
    assert sum(len(e) for e in extras) <= glossary.MAX_EXTRA_TERMS
    assert all(len(e) <= glossary.MAX_SYNONYMS_PER_TERM for e in extras)


def test_lookups_are_deterministic() -> None:
    first = glossary.synonyms_for(("gpu", "notebook", "ram"))
    assert all(glossary.synonyms_for(("gpu", "notebook", "ram")) == first for _ in range(3))
    assert glossary.canonical_text("a Gaming Notebook") == glossary.canonical_text(
        "a gaming notebook"
    )


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("gaming notebook under $900", "gaming laptops under 900"),
        ("Notebook computer for school", "laptops for school"),  # the longest alias wins
        ("two cellphones", "two smartphones"),
        ("flash storage drive", "ssds drive"),
        ("a plain laptop", "a plain laptop"),  # nothing to replace
        ("", ""),
    ],
)
def test_alias_phrases_become_the_category_words(text: str, canonical: str) -> None:
    assert glossary.canonical_text(text) == canonical


def test_phrase_aliases_and_category_words_are_detected() -> None:
    assert glossary.has_phrase_alias("some flash storage") is True
    assert glossary.has_phrase_alias("a cellphone") is False
    assert glossary.is_category_word("Cellphones") is True
    assert glossary.is_category_word("flash") is False


def test_query_text_carries_synonyms_only_when_asked() -> None:
    plain = parse_keywords("notebook 15")
    expanded = parse_keywords("notebook 15", expand=True)
    assert plain is not None
    assert expanded is not None
    assert plain.synonyms == ()
    assert plain.expanded is False
    assert plain.expanded_tsquery == plain.tsquery  # no synonyms: the ADR-0011 query
    assert expanded.terms == plain.terms  # the shopper's own words never change
    assert expanded.expanded_tsquery == "(notebook:* | laptop:* | ultrabook:*) & 15:*"
    assert expanded.expanded_any_tsquery == "notebook:* | 15:* | laptop:* | ultrabook:*"
    assert expanded.tsquery == plain.tsquery


@pytest.mark.parametrize("raw", ["notebook'; DROP TABLE products;--", "gpu & !ram | (x)", "anc:*"])
def test_expanded_queries_stay_free_of_tsquery_syntax(raw: str) -> None:
    query = parse_keywords(raw, expand=True)
    assert query is not None
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789:*&|() ")
    assert set(query.expanded_tsquery + query.expanded_any_tsquery) <= allowed
    assert all(w.isalnum() for extra in query.synonyms for w in extra)


@pytest.mark.parametrize(
    "bad",
    [
        {"Not-Valid": ("x",)},  # the key must be a lowercase word
        {"gpu": ("a", "b", "c", "d")},  # too many synonyms
        {"gpu": ("graphics card",)},  # a synonym must be one word
        {"gpu": ("x" * (glossary.MAX_SYNONYM_LENGTH + 1),)},  # too long
    ],
)
def test_unsafe_glossary_data_is_refused_at_import(
    bad: dict[str, tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(glossary, "TERM_SYNONYMS", bad)
    with pytest.raises(ValueError, match=r"glossary|synonyms"):
        glossary._validate()


def test_an_alias_phrase_that_is_too_long_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(glossary, "_ALIASES", {("a", "b", "c", "d"): "x"})
    with pytest.raises(ValueError, match="too many words"):
        glossary._validate()
