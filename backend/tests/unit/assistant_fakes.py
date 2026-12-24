"""A conversation with the real understanding and search nodes over the demo dataset held in
memory: no database, no Redis, the deterministic mock rules as the model."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import Any

from app.core.redaction import redact_text
from app.integrations.llm import mock_rules
from app.integrations.mcp import sanitize_text
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.budget import read_budget
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import Intent
from app.modules.ai.nodes_intent import parse_intent
from app.modules.ai.nodes_search import rank_candidates, search
from app.modules.ai.state import Conversation, ShownRef
from app.modules.ai.tools.schemas import (
    ListCategoriesOutput,
    ProductCard,
    SearchProductsOutput,
)
from app.modules.ai.turn import TurnDeps, TurnState, stored_intent
from app.modules.catalog.demo_data import brand_slug, load_demo_dataset

DATASET = load_demo_dataset()
CATEGORIES = {c.slug: c for c in DATASET.categories}


def _products(category: str | None) -> list[tuple[int, Any]]:
    return [
        (number, p)
        for number, p in enumerate(DATASET.products, 1)
        if category is None or category in CATEGORIES[p.category_slug].path
    ]


def _card(number: int, product: Any) -> ProductCard:
    category = CATEGORIES[product.category_slug]
    ratings = [r.rating for r in product.reviews]
    stock = product.stock
    availability = "in_stock" if stock.on_hand > stock.low_stock_threshold else "low_stock"
    return ProductCard(
        product_id=number,
        slug=product.slug,
        name=product.name,
        brand=product.brand,
        category_slug=category.slug,
        category_name=category.name,
        price_cents=product.price_cents,
        list_price_cents=product.list_price_cents,
        availability=availability if stock.on_hand else "out_of_stock",
        rating_average=sum(ratings) / len(ratings) if ratings else None,
        rating_count=len(ratings),
        image_url=None,
    )


class Reference:
    async def attributes(self, category_slug: str) -> list[AttributeInfo]:
        return [
            AttributeInfo(
                key=a.key,
                name=a.name,
                data_type=a.data_type,
                unit=a.unit,
                filterable=a.filterable,
                values=tuple(sorted({str(p.specs[a.key]) for _, p in _products(category_slug)}))
                if a.data_type == "text" and a.filterable
                else (),
            )
            for a in DATASET.schemas.get(category_slug, ())
        ]

    async def attribute_keys(self, category_slug: str) -> frozenset[str]:
        return frozenset(a.key for a in DATASET.schemas.get(category_slug, ()))

    async def brands(self) -> list[tuple[str, str]]:
        return sorted({(brand_slug(p.brand), p.brand) for p in DATASET.products})


def _holds(wanted: Any, value: Any) -> bool:
    if isinstance(value, bool):
        return [str(value).lower()] == [v.lower() for v in wanted.values]
    if isinstance(value, str):
        return value.lower() in {v.lower() for v in wanted.values}
    low, high = wanted.minimum, wanted.maximum
    return (low is None or float(value) >= low) and (high is None or float(value) <= high)


class Tools:
    """Counts calls like the gateway: one per categories, search or comparison call."""

    def __init__(self, limit: int = 5) -> None:
        self.limit, self.calls = limit, 0

    @property
    def remaining(self) -> int:
        return self.limit - self.calls

    def _consume(self) -> None:
        if not self.remaining:
            raise AssistantDegraded("budget_exhausted", "tool_call_limit")
        self.calls += 1

    async def categories(self) -> ListCategoriesOutput:
        self._consume()
        items = [
            {"slug": c.slug, "name": c.name, "parent_slug": c.parent_slug, "depth": c.depth}
            for c in DATASET.categories
        ]
        return ListCategoriesOutput.model_validate({"categories": items})

    async def search(self, **wanted: Any) -> SearchProductsOutput:
        self._consume()
        low, high = wanted.get("price_min_cents"), wanted.get("price_max_cents")
        words = (wanted.get("query") or "").split()
        cards = [
            _card(number, p)
            for number, p in _products(wanted.get("category"))
            if (not wanted.get("brands") or brand_slug(p.brand) in wanted["brands"])
            and (low is None or p.price_cents >= low)
            and (high is None or p.price_cents <= high)
            and (not words or any(w in p.name.lower() for w in words))
            and all(_holds(a, p.specs.get(a.key)) for a in wanted.get("attributes") or [])
        ]
        cards = [c for c in cards if c.availability != "out_of_stock"]
        if wanted.get("sort") == "price_asc":
            cards.sort(key=lambda c: c.price_cents)
        else:
            cards.sort(key=lambda c: -(c.rating_average or 0))
        page = wanted.get("page", 1)
        return SearchProductsOutput(
            items=cards[(page - 1) * 20 : page * 20],
            page=page,
            page_size=20,
            total_items=len(cards),
            total_pages=(len(cards) + 19) // 20,
            total_items_capped=False,
        )

    async def specs(self, slugs: list[str]) -> dict[str, dict[str, bool | float | str]]:
        self._consume()
        return {
            p.slug: {k: v if isinstance(v, bool | str) else float(v) for k, v in p.specs.items()}
            for p in DATASET.products
            if p.slug in slugs
        }


class Model:
    async def structured(self, schema: type[Intent], system: str, messages: list[Any]) -> Intent:
        facts = mock_rules.extract_facts(messages[-1].content)
        return schema.model_validate(mock_rules.project(schema, facts))


@dataclass(frozen=True)
class Turn:
    state: TurnState

    @property
    def category(self) -> str | None:
        return self.state.get("category")

    @property
    def shown(self) -> list[ProductCard]:
        return self.state.get("shown", [])

    @property
    def notices(self) -> str:
        return " ".join(self.state.get("notices", []))

    @property
    def question(self) -> str | None:
        return self.state.get("question")

    def filters(self) -> dict[str, tuple[float | None, float | None, list[str]]]:
        return {a.key: (a.minimum, a.maximum, a.values) for a in self.state.get("attributes", [])}

    def spec(self, key: str) -> list[Any]:
        by_slug = {p.slug: p for p in DATASET.products}
        return [by_slug[c.slug].specs[key] for c in self.shown]


class Chat:
    def __init__(self) -> None:
        self.conversation = Conversation(created_at=0.0, touched_at=0.0)
        self.deps = TurnDeps(
            tools=Tools(),  # type: ignore[arg-type]
            llm=Model(),  # type: ignore[arg-type]
            reference=Reference(),
            canary="c",
            max_message_chars=2000,
        )

    def say(self, message: str) -> Turn:
        return asyncio.run(self._say(message))

    async def _say(self, message: str) -> Turn:
        self.deps = replace(self.deps, tools=Tools())  # type: ignore[arg-type]  # per turn
        cleaned = sanitize_text(message, 2000)
        state: TurnState = {
            "text": redact_text(cleaned).text,
            "budget_hint": read_budget(cleaned),
            "conversation": self.conversation,
        }
        state |= await parse_intent(state, self.deps)
        state |= await search(state, self.deps)
        if state.get("question") is None:
            state |= await rank_candidates(state, self.deps)
        self.conversation.last_intent = stored_intent(state["intent"].kind, state)
        if shown := state.get("shown"):
            self.conversation.shown = [
                ShownRef(
                    product_id=c.product_id,
                    slug=c.slug,
                    name=c.name,
                    price_cents=c.price_cents,
                )
                for c in shown
            ]
        return Turn(state)
