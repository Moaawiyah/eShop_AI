"""Retrieval methods of the SHOP-072 benchmark. Every method returns ranked product IDs.

All methods draw only from the products that pass the hard filters (budget and availability);
the vector methods apply the same filters in SQL, so similarity can only reorder them.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from corpus import Doc
from sqlalchemy import Engine, func, select, text
from synonyms import SYNONYMS

from app.integrations.llm.mock_rules import extract_facts
from app.modules.ai import resolve
from app.modules.ai.nodes_search import query_words
from app.modules.catalog.filters import (
    CANDIDATE_THRESHOLD,
    keyword_candidates,
    keyword_match,
    keyword_rank,
)
from app.modules.catalog.models import Product
from app.modules.catalog.query_text import KeywordQuery, parse_keywords

WINDOW = 50
SELLABLE_SQL = (
    "COALESCE(i.on_hand, 0) > 0 AND (CAST(:budget AS int) IS NULL OR p.price_cents <= :budget)"
)
MONEY_SPAN = re.compile(resolve.MONEY.pattern, re.IGNORECASE)


def strip_budget(raw: str) -> str:
    return MONEY_SPAN.sub(" ", raw)


def shop_order(doc: Doc) -> tuple[int, float, int, int, int]:
    """The assistant's order: availability class, rating, rating count, higher price, ID."""
    return (
        0 if doc.availability == "in_stock" else 1,
        -doc.rating,
        -doc.rating_count,
        -doc.price_cents,
        doc.id,
    )


class Retriever:
    def __init__(
        self, engine: Engine, docs: list[Doc], categories: list[tuple[str, str, str | None]]
    ) -> None:
        self.engine = engine
        self.docs = {d.id: d for d in docs}
        self.pairs = [(slug, name) for slug, name, _ in categories]
        parent = {slug: par for slug, _, par in categories}
        self.parents = parent
        self.subtree: dict[str, set[str]] = {slug: {slug} for slug in parent}
        for slug in parent:
            node = parent[slug]
            while node:
                self.subtree[node].add(slug)
                node = parent.get(node)

    def eligible(self, budget_usd: int | None) -> list[int]:
        sql = (
            "SELECT p.id FROM products p LEFT JOIN inventory_items i ON i.product_id = p.id "
            f"WHERE p.status = 'active' AND {SELLABLE_SQL}"
        )
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(sql), {"budget": None if budget_usd is None else budget_usd * 100}
            )
            return [r[0] for r in rows]

    def _keyword_ids(self, query: KeywordQuery, budget: int | None, strict: bool) -> list[int]:
        allowed = set(self.eligible(budget))
        conditions = [Product.status == "active", keyword_candidates(query)]
        if strict:
            conditions.append(keyword_match(query))
        statement = (
            select(Product.id)
            .where(*conditions)
            .order_by(keyword_rank(query).desc(), Product.id.asc())
        )
        threshold = func.set_config(
            "pg_trgm.word_similarity_threshold", str(CANDIDATE_THRESHOLD), True
        )
        with self.engine.connect() as conn:
            conn.execute(select(threshold))
            ids = [r[0] for r in conn.execute(statement)]
        return [i for i in ids if i in allowed]

    def keyword_raw(self, query: dict[str, Any]) -> list[int]:
        """K0: today's keyword search on the whole sentence."""
        parsed = parse_keywords(strip_budget(query["text"]))
        return self._keyword_ids(parsed, query["budget_usd"], True) if parsed else []

    def inferred_category(self, query: dict[str, Any], aliases: bool = False) -> str | None:
        """The category the assistant's node would use: the deterministic mock intent parser's
        generic category if the catalog has it, else the slug-word inference (ADR-0022).
        `aliases=False` is the baseline before SHOP-077 (literal slug words only)."""
        proposed = extract_facts(query["text"])["category"]
        if aliases:  # what `nodes_search.search` does since SHOP-077
            head = resolve.head_category(query["text"], self.pairs)
            chosen = resolve.choose_category(
                proposed if proposed in self.subtree else None, head, self.parents
            )
            return chosen or resolve.infer_category(query["text"], self.pairs)
        if proposed in self.subtree:
            return str(proposed)
        return resolve.category_from_words(resolve.tokens(query["text"]), self.pairs)

    def assistant(self, query: dict[str, Any]) -> list[int]:
        """K1: what the assistant does today: inferred category (shop order) or keywords."""
        budget = query["budget_usd"]
        if category := self.inferred_category(query):
            ids = self.assistant_in(category, budget)
        else:
            intent = SimpleNamespace(keywords=extract_facts(query["text"])["keywords"])
            words = " ".join(query_words({"text": query["text"], "intent": intent}))  # type: ignore[typeddict-item]
            parsed = parse_keywords(words)
            ids = self._keyword_ids(parsed, budget, True) if parsed else []
        return sorted(ids, key=lambda i: shop_order(self.docs[i]))

    def assistant_in(self, category: str, budget: int | None) -> list[int]:
        """The assistant's category listing: eligible products of the subtree, in shop order."""
        allowed = self.subtree[category]
        ids = [i for i in self.eligible(budget) if self.docs[i].category in allowed]
        return sorted(ids, key=lambda i: shop_order(self.docs[i]))

    def keyword_synonyms(self, query: dict[str, Any]) -> list[int]:
        """K2: OR keyword ranking over the words plus curated synonyms (option a)."""
        base = parse_keywords(strip_budget(query["text"]))
        if base is None:
            return []
        terms: list[str] = list(base.terms)
        for term in base.terms:
            terms += SYNONYMS.get(term, ())
        expanded = parse_keywords(" ".join(dict.fromkeys(terms)))
        return self._keyword_ids(expanded, query["budget_usd"], False) if expanded else []

    def vector(
        self,
        table: str,
        vector: Sequence[float],
        budget: int | None,
        categories: set[str] | None = None,
        only: Sequence[int] | None = None,
        limit: int = WINDOW,
    ) -> list[int]:
        """Cosine order over the hard-filtered products (optionally within `categories`/`only`)."""
        literal = "[" + ",".join(f"{x:.6f}" for x in vector) + "]"
        extra = ""
        params: dict[str, Any] = {
            "v": literal,
            "budget": None if budget is None else budget * 100,
            "n": limit,
        }
        if only is not None:
            extra += " AND p.id = ANY(:only)"
            params["only"] = list(only)
        if categories is not None:
            extra += " AND c.slug = ANY(:cats)"
            params["cats"] = sorted(categories)
        sql = (
            f"SELECT p.id FROM bench.{table} e JOIN products p ON p.id = e.product_id "
            "JOIN categories c ON c.id = p.category_id LEFT JOIN inventory_items i ON i.product_id = p.id "
            f"WHERE p.status = 'active' AND {SELLABLE_SQL}{extra} "
            "ORDER BY e.embedding <=> CAST(:v AS vector), p.id LIMIT :n"
        )
        with self.engine.connect() as conn:
            return [r[0] for r in conn.execute(text(sql), params)]


def rrf(*lists: Sequence[int], k: int = 60) -> list[int]:
    score: dict[int, float] = {}
    for ranked in lists:
        for rank, product_id in enumerate(ranked, 1):
            score[product_id] = score.get(product_id, 0.0) + 1 / (k + rank)
    return sorted(score, key=lambda i: (-score[i], i))
