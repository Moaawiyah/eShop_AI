"""Wikidata items (CC0) through its official interfaces: the query service lists the members of a
product class, the action API returns their claims. Requests carry the approved User-Agent."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.integrations.product_data.realworld.sources.base import JsonSource

QUERY_URL = "https://query.wikidata.org/sparql"
API_URL = "https://www.wikidata.org/w/api.php"
BATCH = 50  # the API's limit for anonymous clients
ITEM_ID = re.compile(r"Q[1-9][0-9]{0,11}")
MAX_LAG_SECONDS = "5"


@dataclass(frozen=True, slots=True)
class Quantity:
    amount: Decimal
    unit: str  # an item ID, or "1" without a unit


@dataclass(frozen=True, slots=True)
class Item:
    """Best-rank statements only. `ids`, `quantities`, `texts` and `dates` are keyed by property."""

    id: str
    label: str
    ids: dict[str, tuple[str, ...]] = field(default_factory=dict)
    quantities: dict[str, tuple[Quantity, ...]] = field(default_factory=dict)
    texts: dict[str, tuple[str, ...]] = field(default_factory=dict)
    dates: dict[str, tuple[date, ...]] = field(default_factory=dict)

    def url(self, prop: str | None = None) -> str:
        return f"https://www.wikidata.org/wiki/{self.id}" + (f"#{prop}" if prop else "")


def _best(statements: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preferred statements when there are any, else normal ones; deprecated ones never."""
    preferred = [s for s in statements if s.get("rank") == "preferred"]
    return preferred or [s for s in statements if s.get("rank") == "normal"]


def _values(statements: Sequence[dict[str, Any]]) -> list[tuple[str, Any]]:
    found = []
    for statement in _best(statements):
        data = statement.get("mainsnak", {}).get("datavalue")
        if isinstance(data, dict) and "type" in data and "value" in data:
            found.append((str(data["type"]), data["value"]))
    return found


def parse_item(raw: dict[str, Any]) -> Item | None:
    """None when the item has no English (or language-neutral) label."""
    labels = raw.get("labels") or {}
    label = (labels.get("en") or labels.get("mul") or {}).get("value")
    if not isinstance(label, str) or not ITEM_ID.fullmatch(str(raw.get("id"))):
        return None
    item = Item(raw["id"], label.strip())
    for prop, statements in (raw.get("claims") or {}).items():
        for kind, value in _values(statements):
            if kind == "wikibase-entityid" and ITEM_ID.fullmatch(str(value.get("id"))):
                item.ids[prop] = (*item.ids.get(prop, ()), value["id"])
            elif kind == "string":
                item.texts[prop] = (*item.texts.get(prop, ()), str(value))
            elif kind == "quantity":
                try:
                    amount = Decimal(value["amount"])
                except (InvalidOperation, KeyError):
                    continue
                unit = str(value.get("unit", "1")).rsplit("/", 1)[-1]
                item.quantities[prop] = (*item.quantities.get(prop, ()), Quantity(amount, unit))
            elif kind == "time" and (day := _day(value)) is not None:
                item.dates[prop] = (*item.dates.get(prop, ()), day)
    return item


def _day(value: dict[str, Any]) -> date | None:
    """Only dates known at least to the year; the missing parts read as 1."""
    match = re.match(r"\+(\d{4})-(\d\d)-(\d\d)T", str(value.get("time")))
    if match is None or int(value.get("precision", 0)) < 9:
        return None
    year, month, day = (int(part) for part in match.groups())
    return date(year, max(month, 1), max(day, 1))


class Wikidata(JsonSource):
    name = "wikidata"

    async def members(self, class_id: str) -> list[str]:
        """Items that are an instance of `class_id` and have a manufacturer or a brand."""
        if not ITEM_ID.fullmatch(class_id):
            raise ValueError("not an item ID")
        query = (
            f"SELECT DISTINCT ?item WHERE {{ ?item wdt:P31 wd:{class_id} . "
            "{ ?item wdt:P176 ?maker } UNION { ?item wdt:P1716 ?maker } } ORDER BY ?item LIMIT 3000"
        )
        payload = await self._json("query", QUERY_URL, {"query": query, "format": "json"})
        try:
            bindings = payload["results"]["bindings"]
            ids = [str(row["item"]["value"]).rsplit("/", 1)[-1] for row in bindings]
        except (KeyError, TypeError):
            raise self._invalid("unexpected query result", "query") from None
        return [item for item in ids if ITEM_ID.fullmatch(item)]

    async def items(self, ids: Iterable[str]) -> list[Item]:
        wanted = [i for i in dict.fromkeys(ids) if ITEM_ID.fullmatch(i)]
        found: list[Item] = []
        for start in range(0, len(wanted), BATCH):
            payload = await self._json(
                "get_items",
                API_URL,
                {
                    "action": "wbgetentities",
                    "format": "json",
                    "ids": "|".join(wanted[start : start + BATCH]),
                    "props": "labels|claims",
                    "languages": "en|mul",
                    "maxlag": MAX_LAG_SECONDS,
                },
            )
            entities = payload.get("entities") if isinstance(payload, dict) else None
            if not isinstance(entities, dict):
                raise self._invalid("unexpected item result", "get_items")
            parsed = (parse_item(raw) for raw in entities.values() if isinstance(raw, dict))
            found += [item for item in parsed if item is not None]
        return found
