"""Collection from the approved open-data sources (SHOP-128, ADR-0029): operator use only.

`collect` turns ENERGY STAR or Wikidata records into manifest files; `attach_photographs` adds
reviewed Wikimedia Commons photographs to them. Every request goes through the shared HTTP client,
so it needs `FEATURE_EXTERNAL_PRODUCT_SOURCES`, the host allow-list and an enabled Gatekeeper
policy per source; all are off by default. Output is written to the local manifest folder only.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.bootstrap_integrations import build_http_client
from app.core.settings import Settings
from app.database.redis import RedisStore
from app.integrations.http.client import HttpClient
from app.integrations.product_data.realworld import compose_energy_star, compose_wikidata
from app.integrations.product_data.realworld.compose import Candidate, balanced
from app.integrations.product_data.realworld.manifest import (
    SCHEMA,
    Photograph,
    VerifiedProduct,
    parse_file,
)
from app.integrations.product_data.realworld.sources import (
    CommonsFile,
    EnergyStar,
    Wikidata,
    WikimediaCommons,
)
from app.platform.gatekeeper import Gatekeeper, GatekeeperConfig

logger = logging.getLogger(__name__)
# The contact Wikimedia requires, approved by the owner on 2026-12-22 for Wikimedia only.
WIKIMEDIA_USER_AGENT = "eShop_AI/0.1 (https://github.com/Moaawiyah/eShop_AI)"
# (at most per brand, at most in total): breadth over padding with near-identical models.
LIMITS: dict[str, tuple[int, int]] = {
    "displays": (9, 100),
    "televisions": (12, 24),
    "laptops": (18, 80),
    "desktop-computers": (12, 45),
    "processors": (40, 60),
    "graphics-cards": (30, 35),
    "smartphones": (22, 110),
    "controllers": (12, 14),
}


class PhotographDecision(BaseModel):
    """A reviewed match between a product and a Commons file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str = Field(min_length=3, max_length=300, pattern=r"^[^|#<>\[\]{}\x00-\x1f]+$")
    review: str = Field(min_length=10, max_length=500)
    reviewed_on: date


Decisions = TypeAdapter(dict[str, PhotographDecision])


@asynccontextmanager
async def open_client(settings: Settings) -> AsyncIterator[HttpClient]:
    redis = RedisStore(settings)
    policy = Gatekeeper(redis, GatekeeperConfig.from_settings(settings))
    client = build_http_client(settings, policy)
    try:
        yield client
    finally:
        await client.aclose()
        await redis.close()


def write_manifest(path: Path, products: Iterable[VerifiedProduct]) -> None:
    records = [p.model_dump(mode="json", exclude_none=True) for p in products]
    body = {"schema": SCHEMA, "records": records}
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", "utf-8")


async def energy_star(http: HttpClient, today: date) -> dict[str, list[Candidate]]:
    source = EnergyStar(http)
    picked: dict[str, list[Candidate]] = {}
    for dataset in ("displays", "televisions", "computers"):
        found = compose_energy_star.compose(dataset, await source.rows(dataset), today)
        groups = {dataset: found}
        if dataset == "computers":
            groups = {
                kind: [c for c in found if c.product.category == kind]
                for kind in ("laptops", "desktop-computers")
            }
        for kind, candidates in groups.items():
            per_brand, total = LIMITS[kind]
            picked[kind] = balanced(candidates, per_brand=per_brand, total=total)
    return picked


async def wikidata(http: HttpClient, today: date) -> dict[str, list[Candidate]]:
    source = Wikidata(http, user_agent=WIKIMEDIA_USER_AGENT)
    picked: dict[str, list[Candidate]] = {}
    for kind, class_id in compose_wikidata.CLASSES.items():
        items = await source.items(await source.members(class_id))
        labels = await source.items(sorted(compose_wikidata.label_ids(kind, items)))
        names = {item.id: item.label for item in labels}
        found = compose_wikidata.compose(kind, items, names, today)
        per_brand, total = LIMITS[kind]
        picked[kind] = balanced(found, per_brand=per_brand, total=total)
    return picked


COLLECTORS = {"energy_star": energy_star, "wikidata": wikidata}


async def _collect(settings: Settings, source: str) -> dict[str, list[Candidate]]:
    async with open_client(settings) as http:
        return await COLLECTORS[source](http, datetime.now(UTC).date())


def collect(settings: Settings, source: str, out: Path) -> int:
    """Write one manifest file per kind, and the Commons titles worth reviewing."""
    picked = asyncio.run(_collect(settings, source))
    out.mkdir(parents=True, exist_ok=True)
    titles: dict[str, str] = {}
    for kind, candidates in picked.items():
        write_manifest(out / f"{source}-{kind}.json", [c.product for c in candidates])
        for candidate in candidates:
            if candidate.photograph_title:
                titles[candidate.product.external_id] = candidate.photograph_title
        counts = {"source": source, "kind": kind, "products": len(candidates)}
        logger.info("Collected", extra=counts)
    if titles:
        listing = json.dumps(titles, indent=1, ensure_ascii=False)
        (out / f"{source}-photograph-candidates.txt").write_text(listing + "\n", "utf-8")
    return 0


async def _commons_files(
    settings: Settings, reviewed: Mapping[str, PhotographDecision]
) -> dict[str, CommonsFile | str]:
    async with open_client(settings) as http:
        commons = WikimediaCommons(http, user_agent=WIKIMEDIA_USER_AGENT)
        return await commons.files(decision.title for decision in reviewed.values())


def attach_photographs(settings: Settings, manifest: Path, decisions: Path) -> int:
    """Set `photograph` from the reviewed decisions; the file is the whole truth, so a product
    without a decision loses its photograph. Refused files are reported and not used."""
    reviewed = Decisions.validate_json(decisions.read_text("utf-8"))
    files = asyncio.run(_commons_files(settings, reviewed))
    photographs: dict[str, Photograph] = {}
    for product_id, decision in reviewed.items():
        file = files.get(decision.title, "the file was not returned")
        if isinstance(file, str):
            logger.warning("Photograph refused", extra={"product": product_id, "why": file})
            continue
        photographs[product_id] = Photograph(
            url=file.url,
            page_url=file.page_url,
            license=file.license,
            author=file.author,
            reviewed_on=decision.reviewed_on,
            review=decision.review,
        )
    known: set[str] = set()
    for path in sorted(manifest.glob("*.json")):
        products = parse_file(path.name, path.read_text("utf-8"))
        known |= {p.external_id for p in products}
        write_manifest(
            path,
            [p.model_copy(update={"photograph": photographs.get(p.external_id)}) for p in products],
        )
    for missing in sorted(set(photographs) - known):
        logger.warning("Decision for an unknown product", extra={"product": missing})
    logger.info("Photographs attached", extra={"count": len(known & set(photographs))})
    return 0
