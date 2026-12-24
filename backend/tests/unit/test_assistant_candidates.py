"""The alternative-size searches within the tool-call cap (`candidates.find_candidates`)."""

from __future__ import annotations

import asyncio
from typing import Any

from app.modules.ai.candidates import find_candidates
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.ranking import RankPrefs
from app.modules.ai.tools.schemas import SearchProductsOutput


class Tools:
    """Every size is empty on page one and claims many pages."""

    def __init__(self, calls: int) -> None:
        self.remaining = calls
        self.asked: list[tuple[float, int]] = []

    async def search(self, **wanted: Any) -> SearchProductsOutput:
        assert self.remaining > 0, "a call beyond the cap"
        self.remaining -= 1
        self.asked.append((wanted["attributes"][0].minimum, wanted["page"]))
        return SearchProductsOutput(
            items=[], page=wanted["page"], page_size=20, total_items=60, total_pages=3,
            total_items_capped=False,
        )  # fmt: skip


def run(calls: int, sizes: list[str], reserve: int = 0) -> tuple[Tools, tuple[str, ...]]:
    tools = Tools(calls)
    listed = AttributeConstraint(key="screen_size_in", minimum=1, maximum=99, values=sizes)
    deps = type("Deps", (), {"tools": tools})()
    found = asyncio.run(
        find_candidates(deps, {"text": ""}, "monitors", [listed], RankPrefs(), reserve=reserve)
    )
    return tools, found.unsearched


def test_every_size_is_asked_once_before_any_further_page() -> None:
    tools, unsearched = run(4, ["24", "27", "32"])
    assert tools.asked[:3] == [(24, 1), (27, 1), (32, 1)]
    assert unsearched == ()


def test_sizes_beyond_the_cap_are_returned_not_raised() -> None:
    tools, unsearched = run(4, ["19", "21", "22", "23", "27"])
    assert [size for size, _ in tools.asked] == [19, 21, 22, 23]
    assert unsearched == ("27",)


def test_a_call_is_kept_for_the_spec_checks() -> None:
    tools, unsearched = run(4, ["19", "21", "22", "23"], reserve=1)
    assert (tools.remaining, unsearched) == (1, ("23",))
