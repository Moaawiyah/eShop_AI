"""Keyword fallback queries use the search glossary's product-type words (SHOP-077)."""

from __future__ import annotations

from app.modules.ai.fallback import keyword_queries


def test_a_glossary_product_type_is_tried_as_its_own_query() -> None:
    queries = keyword_queries("a cellphone for long train rides")
    assert queries[0] == "cellphone long train rides"
    assert queries[1] == "cellphone"  # the catalog search expands it to "phone"


def test_a_catalog_noun_is_still_found_first() -> None:
    assert keyword_queries("laptop for video editing")[1] == "laptop"


def test_text_without_content_words_has_no_query() -> None:
    assert keyword_queries("the and for") == []
