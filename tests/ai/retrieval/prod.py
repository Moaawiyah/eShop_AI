"""Production methods of the SHOP-077 benchmark: the real catalog listing and assistant code.

`customer(expand)` runs `ProductListing` (the storefront and the assistant's search tool) on the
whole sentence; `assistant()` is the assistant's search node: the intent category, else the
glossary-aware slug inference, else the keyword query of `query_words`, then the assistant's
availability, rating order. Budget and availability are filters in every call.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

from methods import Retriever, shop_order, strip_budget

from app.integrations.llm.mock_rules import extract_facts
from app.modules.ai.nodes_search import query_words
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.params import ProductListParams


class ProdRetriever:
    def __init__(self, base: Retriever, database: Any) -> None:
        self.base, self.database = base, database
        self.slugs = {d.slug: d.id for d in base.docs.values()}

    async def listing(self, params: dict[str, Any], expand: bool) -> tuple[list[int], float]:
        """`(product IDs best first, milliseconds)` of one production listing request."""
        async with self.database.session() as session:
            start = time.perf_counter()
            result = await ProductListing(session, expand_synonyms=expand).run(
                ProductListParams.model_validate(params)
            )
            ms = (time.perf_counter() - start) * 1000
        return [self.slugs[item.slug] for item in result.items], ms

    @staticmethod
    def filters(query: dict[str, Any]) -> dict[str, Any]:
        budget = query["budget_usd"]
        return {
            "availability": ["in_stock", "low_stock"],
            "page_size": 10,
            **({} if budget is None else {"price_max_cents": budget * 100}),
        }

    async def customer(self, query: dict[str, Any], expand: bool) -> tuple[list[int], float]:
        text = " ".join(strip_budget(query["text"]).split())
        return await self.listing({"q": text, **self.filters(query)}, expand)

    async def assistant(
        self, query: dict[str, Any], aliases: bool = True
    ) -> tuple[list[int], float]:
        start = time.perf_counter()
        if category := self.base.inferred_category(query, aliases=aliases):
            ids = self.base.assistant_in(category, query["budget_usd"])
            return ids, (time.perf_counter() - start) * 1000
        intent = SimpleNamespace(keywords=extract_facts(query["text"])["keywords"])
        words = " ".join(query_words({"text": query["text"], "intent": intent}))  # type: ignore[typeddict-item]
        if not words:
            return [], 0.0
        ids, ms = await self.listing(
            {"q": words, **{**self.filters(query), "page_size": 20}}, aliases
        )
        return sorted(ids, key=lambda i: shop_order(self.base.docs[i])), ms
