"""Approved open-data adapters over a mock transport (ADR-0029): contract, limits and refusals.
No live call: the payloads are small recorded shapes with fictional content."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.integrations.errors import InvalidResponse, PolicyDeniedError, SsrfBlocked
from app.integrations.product_data.realworld.sources import (
    CommonsFile,
    EnergyStar,
    Wikidata,
    WikimediaCommons,
)
from app.integrations.product_data.realworld.sources.energy_star import PAGE_SIZE
from app.platform.outbound_policy import Decision
from tests.integrations.support import Harness, RecordingPolicy, make_harness

pytestmark = pytest.mark.anyio
HOSTS = (
    "data.energystar.gov",
    "query.wikidata.org",
    "www.wikidata.org",
    "commons.wikimedia.org",
)


def serving(payload: Callable[[httpx2.Request], Any], **over: Any) -> Harness:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = payload(request)
        if isinstance(body, httpx2.Response):
            return body
        return httpx2.Response(200, json=body)

    return make_harness(handler, hosts=over.pop("hosts", HOSTS), **over)


async def test_energy_star_reads_every_page_and_only_the_needed_columns() -> None:
    def pages(request: httpx2.Request) -> Any:
        offset = int(request.url.params["$offset"])
        count = PAGE_SIZE if offset == 0 else 2
        return [{"pd_id": str(offset + n), "brand_name": "Vexel"} for n in range(count)]

    harness = serving(pages)
    rows = await EnergyStar(harness.client).rows("displays")
    assert len(rows) == PAGE_SIZE + 2
    assert [r.url.params["$offset"] for r in harness.requests] == ["0", str(PAGE_SIZE)]
    assert "screen_size_inches" in harness.requests[0].url.params["$select"]


@pytest.mark.parametrize("payload", [{"error": True}, [{"pd_id": 5}], ["text"]])
async def test_energy_star_refuses_an_unexpected_shape(payload: Any) -> None:
    with pytest.raises(InvalidResponse):
        await EnergyStar(serving(lambda _: payload).client).rows("displays")


async def test_a_page_that_is_not_json_is_refused() -> None:
    html = httpx2.Response(200, text="<html>", headers={"content-type": "text/html"})
    with pytest.raises(InvalidResponse, match="content type"):
        await EnergyStar(serving(lambda _: html).client).rows("displays")


async def test_nothing_is_sent_without_a_gatekeeper_decision_or_an_allowed_host() -> None:
    denied = serving(lambda _: [], policy=RecordingPolicy(Decision.deny("provider_disabled")))
    with pytest.raises(PolicyDeniedError):
        await EnergyStar(denied.client).rows("displays")
    blocked = serving(lambda _: [], hosts=("other.example.org",))
    with pytest.raises(SsrfBlocked):
        await EnergyStar(blocked.client).rows("displays")
    assert denied.requests == blocked.requests == []


async def test_wikidata_lists_members_and_reads_items_in_batches() -> None:
    def answer(request: httpx2.Request) -> Any:
        if request.url.host == "query.wikidata.org":
            values = [{"item": {"value": f"http://www.wikidata.org/entity/Q{n}"}} for n in (1, 2)]
            return {"results": {"bindings": values}}
        ids = request.url.params["ids"].split("|")
        return {"entities": {i: {"id": i, "labels": {"en": {"value": f"Item {i}"}}} for i in ids}}

    harness = serving(answer)
    source = Wikidata(harness.client, user_agent="Demo/1 (https://example.org)")
    assert await source.members("Q9") == ["Q1", "Q2"]
    items = await source.items([f"Q{n}" for n in range(1, 61)] + ["not-an-id", "Q1"])
    assert len(items) == 60
    assert len(harness.requests) == 3
    assert {r.headers["user-agent"] for r in harness.requests} == {"Demo/1 (https://example.org)"}


async def test_wikidata_never_puts_foreign_text_into_a_query() -> None:
    harness = serving(lambda _: {})
    with pytest.raises(ValueError, match="item ID"):
        await Wikidata(harness.client).members("Q1 } DROP")
    assert harness.requests == []
    with pytest.raises(InvalidResponse):
        await Wikidata(harness.client).members("Q1")
    with pytest.raises(InvalidResponse):
        await Wikidata(harness.client).items(["Q1"])


def commons_page(title: str = "Photo.jpg", **over: Any) -> dict[str, Any]:
    info = {
        "url": "https://upload.example.org/Photo.jpg?utm_source=x",
        "thumburl": "https://upload.example.org/thumb/960px-Photo.jpg?utm_source=x",
        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Photo.jpg",
        "mime": over.pop("mime", "image/jpeg"),
        "width": 2000,
        "height": 1500,
        "extmetadata": {
            "LicenseShortName": {"value": over.pop("licence", "CC BY 4.0")},
            "Artist": {"value": over.pop("artist", '<a href="//x" onclick="y">Pat &amp; Co</a>')},
        },
    }
    categories = [{"title": f"Category:{c}"} for c in over.pop("categories", ["Vexel Strider"])]
    return {"title": f"File:{title}", "imageinfo": [info], "categories": categories, **over}


async def lookup(page: dict[str, Any]) -> CommonsFile | str:
    harness = serving(lambda _: {"query": {"pages": [page]}})
    return (await WikimediaCommons(harness.client).files(["Photo.jpg"]))["Photo.jpg"]


async def test_commons_returns_plain_credit_and_untracked_links() -> None:
    file = await lookup(commons_page())
    assert isinstance(file, CommonsFile)
    assert (file.author, file.license) == ("Pat & Co", "cc-by-4.0")
    assert file.url == "https://upload.example.org/thumb/960px-Photo.jpg"


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        (commons_page(licence="CC BY-NC 4.0"), "licence not permitted"),
        (commons_page(licence=""), "licence not permitted"),
        (commons_page(categories=["License review needed"]), "licence not settled"),
        (commons_page(categories=["Deletion requests/2026"]), "licence not settled"),
        (commons_page(categories=["Still images of YouTube videos"]), "without a completed review"),
        (commons_page(categories=["Flickr images needing human review"]), "licence not settled"),
        (commons_page(mime="image/svg+xml"), "not a photograph"),
        (commons_page(artist="<b></b>"), "no author"),
        ({"title": "File:Photo.jpg", "missing": True}, "does not exist"),
    ],
)
async def test_commons_refuses_a_file_it_may_not_use(page: dict[str, Any], reason: str) -> None:
    result = await lookup(page)
    assert isinstance(result, str)
    assert reason in result


async def test_a_video_still_with_a_completed_review_is_usable() -> None:
    reviewed = "Files from external sources with reviewed licenses"
    file = await lookup(commons_page(categories=["Images from YouTube", reviewed]))
    assert isinstance(file, CommonsFile)


async def test_commons_reports_a_malformed_answer() -> None:
    harness = serving(lambda _: json.loads('{"query": {}}'))
    with pytest.raises(InvalidResponse):
        await WikimediaCommons(harness.client).files(["Photo.jpg"])
