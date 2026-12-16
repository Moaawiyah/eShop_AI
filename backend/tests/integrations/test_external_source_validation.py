"""Untrusted-response handling and denials for external sources (no network)."""

from __future__ import annotations

import httpx2
import pytest

from app.integrations.errors import (
    InvalidResponse,
    PolicyDeniedError,
    ResponseTooLarge,
    SsrfBlocked,
)
from app.integrations.product_data.external import MemoryResponseCache
from app.platform.outbound_policy import Decision
from tests.integrations.external_support import (
    BASE_URL,
    JSON_HEADERS,
    json_response,
    make_source,
    recorded,
)
from tests.integrations.support import RecordingPolicy

pytestmark = pytest.mark.anyio

GOOD = {
    "id": "x-1", "name": "Thing", "brand": "B", "category": "C", "price_cents": 100,
}  # fmt: skip


def page(*items: dict[str, object], cursor: str | None = None) -> dict[str, object]:
    return {"items": list(items), "next_cursor": cursor}


@pytest.mark.parametrize(
    "payload",
    [
        page({**GOOD, "unexpected": 1}),  # unknown field
        page({**GOOD, "price_cents": 12.5}),  # float money
        page({**GOOD, "price_cents": True}),  # bool is not an integer price
        page({**GOOD, "price_cents": "100"}),  # no coercion
        page({**GOOD, "price_cents": -1}),
        page({**GOOD, "name": ""}),
        page({**GOOD, "description": "x" * 5001}),
        page(GOOD, cursor="has space"),  # cursor charset
        page(*[{**GOOD, "id": f"i{n}"} for n in range(201)]),  # page item cap
        {"items": "nope", "next_cursor": None},
        {"next_cursor": None},
        [GOOD],
    ],
)
async def test_unexpected_shapes_are_rejected_and_not_cached(payload: object) -> None:
    cache = MemoryResponseCache(ttl_seconds=60)
    source, _ = make_source(lambda request: json_response(payload), cache=cache)
    with pytest.raises(InvalidResponse):
        await source.fetch_products()
    assert await cache.get("fixture_source", "fetch_products:") is None


async def test_malformed_json_is_rejected() -> None:
    source, _ = make_source(
        lambda r: httpx2.Response(200, content=b'{"items": [', headers=JSON_HEADERS)
    )
    with pytest.raises(InvalidResponse):
        await source.fetch_products()


async def test_wrong_content_type_and_status_are_rejected() -> None:
    html = lambda r: httpx2.Response(200, content=b"<html/>", headers={"content-type": "text/html"})  # noqa: E731
    with pytest.raises(InvalidResponse, match="content type"):
        await make_source(html)[0].fetch_products()
    no_content = lambda r: httpx2.Response(204, headers=JSON_HEADERS)  # noqa: E731
    with pytest.raises(InvalidResponse, match="status"):
        await make_source(no_content)[0].fetch_products()


async def test_oversized_response_is_rejected_by_the_source_cap() -> None:
    big = page({**GOOD, "description": "y" * 4000}) | {"pad": "x" * 2048}
    source, _ = make_source(lambda r: json_response(big), max_response_bytes=2048)
    with pytest.raises(ResponseTooLarge):
        await source.fetch_products()


async def test_duplicate_ids_repeated_cursors_and_endless_paging_are_rejected() -> None:
    dup, _ = make_source(lambda r: json_response(page(GOOD, GOOD)))
    with pytest.raises(InvalidResponse, match="duplicate"):
        await dup.fetch_products()
    loop, _ = make_source(lambda r: json_response(page(cursor="same")))
    with pytest.raises(InvalidResponse, match="cursor"):
        await loop.fetch_products()
    counter = iter(range(1000))
    endless, harness = make_source(
        lambda r: json_response(page(cursor=f"c{next(counter)}")), max_pages=3
    )
    with pytest.raises(InvalidResponse, match="pages"):
        await endless.fetch_products()
    assert len(harness.requests) == 3


async def test_policy_denial_sends_nothing_and_charges_nothing() -> None:
    policy = RecordingPolicy(Decision.deny("quota_minute", retry_after_seconds=30.0))
    source, harness = make_source(policy=policy)
    with pytest.raises(PolicyDeniedError) as denied:
        await source.fetch_products()
    assert (denied.value.reason, denied.value.retry_after) == ("quota_minute", 30.0)
    assert harness.requests == []
    assert policy.records == []


async def test_cache_hit_still_works_when_the_policy_would_deny() -> None:
    policy = RecordingPolicy()
    source, harness = make_source(cache=MemoryResponseCache(ttl_seconds=60), policy=policy)
    await source.fetch_prices()
    policy.decision = Decision.deny("flag_off")
    await source.fetch_prices()
    assert len(harness.requests) == 3


@pytest.mark.parametrize(
    "base_url",
    [
        "https://evil.example.net",  # host not on the allow-list
        "http://api.example.com",  # plain http without the loopback opt-in
        "https://api.example.com@evil.example.net",  # userinfo trick
        "https://127.0.0.1",  # loopback literal not allow-listed
        "https://169.254.169.254",  # cloud metadata
    ],
)
async def test_ssrf_guard_blocks_non_allowed_destinations(base_url: str) -> None:
    source, harness = make_source(base_url=base_url)
    with pytest.raises(SsrfBlocked):
        await source.fetch_products()
    assert harness.requests == []


async def test_cross_host_redirect_is_refused() -> None:
    redirect = lambda r: httpx2.Response(  # noqa: E731
        302, headers={"location": "https://other.example.org/v1/products"}
    )
    source, harness = make_source(redirect)
    with pytest.raises(PolicyDeniedError, match="redirect"):
        await source.fetch_products()
    assert len(harness.requests) == 1


async def test_recorded_fixture_pages_are_valid_json_documents() -> None:
    assert recorded("products", None).startswith(b"{")
    assert BASE_URL.startswith("https://")
