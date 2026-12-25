"""A named product is confirmed through the tools before it is compared (finding m6-05)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import cast

import pytest

from app.modules.ai.gateway import ProductName
from app.modules.ai.nodes_compare import Picked, _confirm
from app.modules.ai.turn import TurnDeps

pytestmark = pytest.mark.anyio
AERO = ProductName("lumora-aero", "Lumora Aero", "Lumora")


@dataclass
class Card:
    slug: str


@dataclass
class Page:
    items: list[Card] = field(default_factory=list)


@dataclass
class Tools:
    listed: list[str]
    known: list[str]

    async def search(self, **_: object) -> Page:
        return Page([Card(slug) for slug in self.listed])

    async def specs(self, slugs: list[str]) -> list[str]:
        return [s for s in slugs if s in self.known]


async def confirmed(tools: Tools) -> Picked:
    @dataclass
    class Deps:
        tools: Tools

    picked = Picked()
    await _confirm(AERO, picked, cast(TurnDeps, Deps(tools)))
    return picked


async def test_a_product_the_search_page_leaves_out_is_asked_for_by_itself() -> None:
    picked = await confirmed(Tools(listed=["other"], known=["lumora-aero"]))
    assert picked.products == {"lumora-aero": "Lumora Aero"}
    assert picked.notices == []


async def test_a_product_no_tool_returns_is_called_unavailable() -> None:
    picked = await confirmed(Tools(listed=[], known=[]))
    assert picked.products == {}
    assert "Lumora Aero" in picked.notices[0]
