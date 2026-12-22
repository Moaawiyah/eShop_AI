"""Listing filters as named condition groups (ADR-0011).

Keywords are matched once per request (`CatalogRepository.keyword_matches`)
and the resulting IDs form the `q` group. Facet counts apply every group
except the facet's own, so values within one facet combine with OR and
selecting an unselected value returns exactly the count shown. Attribute keys
and values are checked against the category's filterable attributes; values
become bound parameters only.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    and_,
    any_,
    case,
    exists,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY

from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.domain import AttributeType, CatalogValidationError, validate_spec_value
from app.modules.catalog.errors import InvalidFilterError
from app.modules.catalog.models import Brand, Product, ProductImage, ProductSpec
from app.modules.catalog.params import AttributeFilter, ProductListParams
from app.modules.catalog.query_text import KeywordQuery
from app.modules.inventory import availability_rows

CANDIDATE_THRESHOLD = 0.3  # per-term trigram similarity of the index-backed prefilter
MATCH_THRESHOLD = 0.5  # whole-query trigram word similarity (ADR-0011)
Group = list[ColumnElement[bool]]


def keyword_candidates(query: KeywordQuery) -> ColumnElement[bool]:
    """Index-backed prefilter: any term (or glossary synonym) matches by prefix, or any term by
    trigram similarity (`%>` uses `pg_trgm.word_similarity_threshold`, set per transaction)."""
    words = query.expanded_any_tsquery if query.expanded else query.any_tsquery
    tsquery = func.to_tsquery("english", words)
    trigrams = [Product.search_text.bool_op("%>")(term) for term in query.terms]
    return or_(Product.search_vector.bool_op("@@")(tsquery), *trigrams)


def exact_keyword_match(query: KeywordQuery) -> ColumnElement[bool]:
    """ADR-0011 rule on the shopper's own words: all terms as prefixes, or whole-query word
    similarity (typos). Never uses synonyms."""
    tsquery = func.to_tsquery("english", query.tsquery)
    similarity = func.word_similarity(query.text, Product.search_text)
    return or_(Product.search_vector.bool_op("@@")(tsquery), similarity >= MATCH_THRESHOLD)


def keyword_match(query: KeywordQuery) -> ColumnElement[bool]:
    """The ADR-0011 rule, widened (SHOP-077) when the query carries synonyms: every term must
    match as itself or as one of its synonyms. Only the text match widens; filters never do."""
    exact = exact_keyword_match(query)
    if not query.expanded:
        return exact
    tsquery = func.to_tsquery("english", query.expanded_tsquery)
    return or_(exact, Product.search_vector.bool_op("@@")(tsquery))


def all_words_match(query: KeywordQuery) -> ColumnElement[bool]:
    """Every term, as itself or as a glossary synonym; no similarity (index-backed)."""
    words = query.expanded_tsquery if query.expanded else query.tsquery
    return Product.search_vector.bool_op("@@")(func.to_tsquery("english", words))


def keyword_rank(query: KeywordQuery) -> ColumnElement[Any]:
    """Full-text rank plus trigram word similarity (ADR-0011)."""
    words = query.expanded_any_tsquery if query.expanded else query.any_tsquery
    tsquery = func.to_tsquery("english", words)
    return func.ts_rank(Product.search_vector, tsquery) + func.word_similarity(
        query.text, Product.search_text
    )


def keyword_order(query: KeywordQuery) -> list[ColumnElement[Any]]:
    """Relevance order. Without synonyms it is the ADR-0011 rank. With synonyms, matches of the
    shopper's own words come first, in exactly the order they had before (an exact name or SKU
    match stays first); synonym-only matches follow, ranked over the expanded words."""
    if not query.expanded:
        return [keyword_rank(query).desc()]
    plain = KeywordQuery(query.terms)
    exact = exact_keyword_match(plain)
    score = case((exact, keyword_rank(plain)), else_=keyword_rank(query))
    return [case((exact, 1), else_=0).desc(), score.desc()]


def names_first(phrase: str) -> list[ColumnElement[Any]]:
    """Products whose name has the shopper's words in a row, the closest name first ("xbox
    series x" before its controllers). Single letters count here, unlike in the keywords."""
    name = func.regexp_replace(func.lower(Product.name), "[^a-z0-9]+", " ", "g")
    has_phrase = func.strpos(func.concat(" ", name, " "), f" {phrase} ") > 0
    return [
        case((has_phrase, 1), else_=0).desc(),
        case((has_phrase, func.similarity(name, phrase)), else_=0.0).desc(),
    ]


def ids_array(ids: Sequence[int]) -> ColumnElement[Any]:
    """One bound `bigint[]` parameter, whatever the number of IDs."""
    return literal(list(ids), ARRAY(BigInteger))


class FilterSet:
    def __init__(self) -> None:
        self.groups: dict[str, Group] = {}

    def add(self, name: str, condition: ColumnElement[bool]) -> None:
        self.groups.setdefault(name, []).append(condition)

    def all(self) -> Group:
        return [c for group in self.groups.values() for c in group]

    def excluding(self, name: str) -> Group:
        return [c for key, group in self.groups.items() if key != name for c in group]


def build_filters(
    params: ProductListParams,
    keyword_ids: Sequence[int] | None,
    category_ids: Sequence[int] | None,
    attributes: Sequence[AttributeRow],
) -> FilterSet:
    filters = FilterSet()
    if keyword_ids is not None:  # matched once per request, see `CatalogRepository`
        filters.add("q", Product.id == any_(ids_array(keyword_ids)))
    if category_ids is not None:
        filters.add("category", Product.category_id.in_(category_ids))
    if params.brand:
        brand_ids = select(Brand.id).where(Brand.slug.in_(params.brand))
        filters.add("brand", Product.brand_id.in_(brand_ids.scalar_subquery()))
    if params.price_min_cents is not None:
        filters.add("price", Product.price_cents >= params.price_min_cents)
    if params.price_max_cents is not None:
        filters.add("price", Product.price_cents <= params.price_max_cents)
    if params.availability:
        rows = availability_rows()
        matching = select(rows.c.product_id).where(rows.c.availability.in_(params.availability))
        condition: ColumnElement[bool] = Product.id.in_(matching.scalar_subquery())
        if "out_of_stock" in params.availability:  # products without a stock row
            condition = or_(condition, ~Product.id.in_(select(rows.c.product_id).scalar_subquery()))
        filters.add("availability", condition)
    if params.has_photo is not None:
        photo = exists().where(ProductImage.product_id == Product.id)
        filters.add("photo", photo if params.has_photo else ~photo)
    if params.rating_min is not None:
        filters.add("rating", Product.rating_average >= params.rating_min)
    by_key = {a.key: a for a in attributes if a.filterable}
    for key, attribute_filter in params.attributes.items():
        attribute = by_key.get(key)
        if attribute is None:
            raise InvalidFilterError(f"Unknown or non-filterable attribute: {key}.")
        filters.add(f"attr.{key}", _attribute_condition(attribute, attribute_filter))
    return filters


def _attribute_condition(attribute: AttributeRow, wanted: AttributeFilter) -> ColumnElement[bool]:
    data_type = AttributeType(attribute.data_type)
    column = {
        AttributeType.NUMERIC: ProductSpec.value_numeric,
        AttributeType.TEXT: ProductSpec.value_text,
        AttributeType.BOOLEAN: ProductSpec.value_bool,
    }[data_type]
    conditions: list[ColumnElement[bool]] = []
    if wanted.values:
        conditions.append(column.in_([_value(attribute, data_type, v) for v in wanted.values]))
    for bound, operator in ((wanted.minimum, column.__ge__), (wanted.maximum, column.__le__)):
        if bound is not None:
            if data_type is not AttributeType.NUMERIC:
                raise InvalidFilterError(
                    f"Range filters need a numeric attribute: {attribute.key}."
                )
            conditions.append(operator(_value(attribute, data_type, bound)))
    return exists().where(
        ProductSpec.product_id == Product.id,
        ProductSpec.attribute_id == attribute.id,
        and_(*conditions),
    )


def _value(attribute: AttributeRow, data_type: AttributeType, raw: str) -> Decimal | str | bool:
    try:
        if data_type is AttributeType.NUMERIC:
            return validate_spec_value(data_type, Decimal(raw))
        if data_type is AttributeType.BOOLEAN:
            return validate_spec_value(data_type, {"true": True, "false": False}[raw])
        return validate_spec_value(data_type, raw)
    except (ArithmeticError, KeyError, CatalogValidationError) as error:
        raise InvalidFilterError(f"Invalid value for attribute filter: {attribute.key}.") from error
