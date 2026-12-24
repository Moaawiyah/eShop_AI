"""Keyword matching and the narrow facet subquery (ADR-0011): SQLAlchemy
expressions with bound parameters only."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.filters import (
    CANDIDATE_THRESHOLD,
    all_words_match,
    keyword_candidates,
    keyword_match,
    keyword_order,
    names_first,
)
from app.modules.catalog.models import Product
from app.modules.catalog.params import MAX_RESULT_WINDOW
from app.modules.catalog.query_text import KeywordQuery, parse_keywords
from app.modules.catalog.shopper_words import corrected
from app.modules.inventory import Availability, availability_rows

# Bounds per-request work. Equal to the deepest page a client may request, so at the
# PRD catalog scale (10,000 products) every match is kept. When more products match,
# only the most relevant are listed, counted and faceted (before every other filter)
# and the response says so (`Pagination.total_items_capped`).
MAX_KEYWORD_MATCHES = MAX_RESULT_WINDOW


@dataclass(frozen=True, slots=True)
class KeywordMatches:
    ids: list[int]
    capped: bool


async def keyword_matches(
    session: AsyncSession, query: KeywordQuery, *, words: str | None = None
) -> KeywordMatches:
    """IDs of the most relevant active products matching the keywords, best first.

    With `words` (the search text of a catalog with genuine names, SHOP-128) products that have
    every word are the whole answer when there are any ("4k monitor" lists no 1080p one). When
    there are none, a mistyped product type is corrected; only then the similarity rule applies.

    Evaluated once per request: whole-query trigram similarity cannot use an
    index, so it runs only on rows the index-backed prefilter selects."""
    threshold = func.set_config("pg_trgm.word_similarity_threshold", str(CANDIDATE_THRESHOLD), True)
    await session.execute(select(threshold))
    attempts: list[tuple[KeywordQuery, tuple[ColumnElement[bool], ...]]] = [
        (query, (keyword_candidates(query), keyword_match(query)))
    ]
    order: list[ColumnElement[Any]] = []
    if words is not None:
        fixed = parse_keywords(corrected(words), expand=query.expanded) or query
        attempts = [*((q, (all_words_match(q),)) for q in (query, fixed)), *attempts]
        phrase = " ".join(re.findall(r"[a-z0-9]+", words))
        order = names_first(phrase) if " " in phrase else []
    ids: list[int] = []
    for wanted, rule in attempts:
        statement = (
            select(Product.id)
            .where(Product.status == ProductStatus.ACTIVE.value, *rule)
            .order_by(*order, *keyword_order(wanted), Product.id.asc())
            .limit(MAX_KEYWORD_MATCHES + 1)
        )
        ids = list((await session.scalars(statement)).all())
        if ids:
            break
    return KeywordMatches(ids[:MAX_KEYWORD_MATCHES], len(ids) > MAX_KEYWORD_MATCHES)


def matching_products(conditions: Sequence[ColumnElement[bool]]) -> Any:
    """Narrow subquery of active products passing the conditions (for facets)."""
    availability = availability_rows()
    return (
        select(
            Product.id,
            Product.brand_id,
            Product.category_id,
            Product.price_cents,
            Product.rating_average,
            func.coalesce(availability.c.availability, Availability.OUT_OF_STOCK.value).label(
                "availability"
            ),
        )
        .outerjoin(availability, availability.c.product_id == Product.id)
        .where(Product.status == ProductStatus.ACTIVE.value, *conditions)
        .subquery()
    )
