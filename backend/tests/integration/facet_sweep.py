"""AC-006 check: selecting any single facet value returns exactly its count."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx

ListParams = dict[str, Any]


async def total(client: httpx.AsyncClient, path: str, params: ListParams) -> int:
    response = await client.get(path, params=params)
    assert response.status_code == 200, (params, response.text)
    count: int = response.json()["pagination"]["total_items"]
    return count


async def assert_facet_counts(client: httpx.AsyncClient, path: str, params: ListParams) -> int:
    """Check every facet value of one listing; returns the number of values checked."""
    facets = (await client.get(path, params=params)).json()["facets"]
    selections: list[tuple[str, str, int]] = [
        ("brand", f["value"], f["count"]) for f in facets["brands"]
    ]
    selections += [("availability", f["value"], f["count"]) for f in facets["availability"]]
    selections += [("rating_min", f["value"], f["count"]) for f in facets["rating"]]
    selections += [("category", f["value"], f["count"]) for f in facets["categories"]]
    for attribute in facets["attributes"]:
        key = f"attr.{attribute['key']}"
        selections += [(key, f["value"], f["count"]) for f in attribute["values"]]
    for name, value, count in selections:
        selected = {**params, name: value}
        assert await total(client, path, selected) == count, (name, value, params)
    return len(selections)
