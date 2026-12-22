"""Product listing and keyword search use case (FR-SRCH-001 to 006, ADR-0011).

Read-only. Keywords are matched once (ranked IDs); the count, the page and the
facet queries then filter by those IDs in the same read transaction.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import presenters
from app.modules.catalog.categories import CategoryTree, effective_attributes
from app.modules.catalog.errors import CategoryNotFoundError, InvalidFilterError
from app.modules.catalog.facets import FacetQueries
from app.modules.catalog.filters import build_filters
from app.modules.catalog.models import Product
from app.modules.catalog.params import ProductListParams
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.catalog.query_text import KeywordQuery, parse_keywords
from app.modules.catalog.repository import CatalogRepository, ProductRow
from app.modules.catalog.schemas import Pagination, ProductListResponse
from app.modules.catalog.search_queries import keyword_matches
from app.modules.catalog.shopper_words import shopper_words

SORTS: dict[str, list[ColumnElement[Any]]] = {
    "newest": [Product.created_at.desc(), Product.id.desc()],
    "price_asc": [Product.price_cents.asc(), Product.id.asc()],
    "price_desc": [Product.price_cents.desc(), Product.id.desc()],
    "rating": [
        Product.rating_average.desc().nulls_last(),
        Product.rating_count.desc(),
        Product.id.asc(),
    ],
}


class ProductListing:
    def __init__(
        self,
        session: AsyncSession,
        *,
        expand_synonyms: bool = True,
        profile: CatalogProfile = SYNTHETIC_PROFILE,
    ) -> None:
        """`expand_synonyms`: widen the keyword match with the search glossary (SHOP-077). It
        never touches filters, and facets are computed on the same matched set as the list."""
        self._session = session
        self._expand = expand_synonyms
        self._profile = profile
        self._repository = CatalogRepository(session)

    async def run(self, params: ProductListParams) -> ProductListResponse:
        if not self._profile.ratings_enabled and (
            params.rating_min is not None or params.sort == "rating"
        ):
            raise InvalidFilterError("This catalog has no ratings to filter or sort by.")
        genuine = self._profile.sources_required
        words = shopper_words(params.q) if genuine and params.q is not None else params.q
        query = self._keywords(words)
        tree = CategoryTree(await self._repository.categories())
        category_ids, parent_id, attributes = None, None, []
        if params.category is not None:
            row = tree.by_slug.get(params.category)
            if row is None:
                raise CategoryNotFoundError
            parent_id, category_ids = row.id, tree.subtree_ids(row.id)
            schema = await self._repository.attributes([c.id for c in tree.path(row.id)])
            attributes = effective_attributes(tree, row.id, schema)
        if params.attributes and params.category is None:
            raise InvalidFilterError("Attribute filters require a category.")
        matches = (
            None
            if query is None
            else await keyword_matches(self._session, query, words=words if genuine else None)
        )
        keyword_ids = None if matches is None else matches.ids
        filters = build_filters(params, keyword_ids, category_ids, attributes)
        if keyword_ids is not None and params.effective_sort == "relevance":
            total, rows = await self._relevance_page(params, keyword_ids, filters.all())
        else:
            conditions = filters.all()
            total = await self._repository.count(conditions)
            rows = await self._repository.page(
                conditions, SORTS[params.effective_sort], params.page_size, params.offset
            )
        images = await self._repository.primary_images([r.product.id for r in rows])
        facets = await FacetQueries(self._session, ratings=self._profile.ratings_enabled).facets(
            filters, tree, parent_id, attributes
        )
        return ProductListResponse(
            items=[presenters.summary(r, images.get(r.product.id)) for r in rows],
            pagination=Pagination(
                page=params.page,
                page_size=params.page_size,
                total_items=total,
                total_pages=(total + params.page_size - 1) // params.page_size,
                total_items_capped=matches is not None and matches.capped,
            ),
            facets=facets,
        )

    def _keywords(self, raw: str | None) -> KeywordQuery | None:
        if raw is None:
            return None
        query = parse_keywords(raw, expand=self._expand)
        if query is None:
            raise InvalidFilterError(
                "The search query needs a number or a word of at least two letters."
            )
        return query

    async def _relevance_page(
        self,
        params: ProductListParams,
        keyword_ids: list[int],
        conditions: list[ColumnElement[bool]],
    ) -> tuple[int, list[ProductRow]]:
        """Keep the relevance order of the ranked IDs; linear in the match count."""
        matching = await self._repository.matching_ids(conditions)
        ordered = [i for i in keyword_ids if i in matching]
        page = ordered[params.offset : params.offset + params.page_size]
        return len(ordered), await self._repository.by_ids(page)
