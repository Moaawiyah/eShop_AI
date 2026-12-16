"""`fixture_source` against the shared product-data contract and its mapping/cache rules."""

from __future__ import annotations

import pytest

from app.integrations.errors import InvalidResponse, RateLimited
from app.integrations.product_data.external import MemoryResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from app.integrations.product_data.models import PriceRecord, ProductRecord
from tests.integrations.contract import ProductDataContract
from tests.integrations.external_support import json_response, make_source
from tests.integrations.support import RecordingPolicy

pytestmark = pytest.mark.anyio


class TestFixtureSourceContract(ProductDataContract):
    @pytest.fixture
    def adapter(self) -> FixtureProductSource:
        return make_source()[0]


async def test_pages_are_followed_and_mapped_to_port_records() -> None:
    source, harness = make_source()
    products = list(await source.fetch_products())
    assert [p.external_id for p in products] == [f"fx-100{n}" for n in range(1, 6)]
    assert products[0] == ProductRecord(
        external_id="fx-1001", name="Fixture Laptop 15", brand="Fixbrand", category="Laptops",
        price_cents=129900, description="Synthetic laptop", sku="FXL-15",
        gtin="4006381333931", mpn="FL-15",
    )  # fmt: skip
    prices = list(await source.fetch_prices())
    assert isinstance(prices[0], PriceRecord)
    assert (prices[0].price_cents, prices[0].simulated) == (129900, False)
    assert prices[0].observed_at is not None
    assert len(harness.requests) == 6  # three pages each, one logical GET per page
    assert {r.headers["accept"] for r in harness.requests} == {"application/json"}


async def test_cache_hit_makes_no_request_and_charges_no_quota() -> None:
    policy = RecordingPolicy()
    source, harness = make_source(cache=MemoryResponseCache(ttl_seconds=60), policy=policy)
    first = await source.fetch_products()
    checks = len(policy.checks)
    assert checks == len(harness.requests) == 3
    assert await source.fetch_products() == first
    assert len(harness.requests) == 3  # no call
    assert len(policy.checks) == checks  # no quota charge


async def test_cache_expires_after_the_ttl() -> None:
    now = [0.0]
    cache = MemoryResponseCache(ttl_seconds=60, clock=lambda: now[0])
    source, harness = make_source(cache=cache)
    await source.fetch_prices()
    now[0] = 59.0
    await source.fetch_prices()
    assert len(harness.requests) == 3
    now[0] = 61.0
    await source.fetch_prices()
    assert len(harness.requests) == 6


async def test_failed_or_invalid_responses_are_never_cached() -> None:
    cache = MemoryResponseCache(ttl_seconds=60)
    calls: list[int] = []

    def handler(request: object) -> object:
        calls.append(1)
        return json_response({"items": [], "next_cursor": None, "extra": 1})

    source, _ = make_source(handler, cache=cache)
    for _ in range(2):
        with pytest.raises(InvalidResponse, match="validation"):
            await source.fetch_products()
    assert len(calls) == 2


async def test_corrupt_cache_entry_is_a_miss() -> None:
    cache = MemoryResponseCache(ttl_seconds=60)
    await cache.set("fixture_source", "fetch_products:", b"{not json")
    source, harness = make_source(cache=cache)
    assert len(await source.fetch_products()) == 5
    assert len(harness.requests) == 3


async def test_retry_after_is_honoured_then_the_call_succeeds() -> None:
    state = {"n": 0}

    def handler(request: object) -> object:
        state["n"] += 1
        if state["n"] == 1:
            return json_response({"error": "slow down"}, 429, **{"retry-after": "2"})
        return json_response({"items": [], "next_cursor": None})

    source, harness = make_source(handler)
    assert list(await source.fetch_products()) == []
    assert len(harness.requests) == 2
    assert harness.time.sleeps
    assert harness.time.sleeps[0] >= 2.0  # waited at least Retry-After


async def test_persistent_429_surfaces_a_bounded_transient_error_for_the_job_runner() -> None:
    def handler(request: object) -> object:
        return json_response({"error": "slow"}, 429, **{"retry-after": "9999"})

    source, harness = make_source(handler, max_retry_after_seconds=120.0)
    with pytest.raises(RateLimited) as error:
        await source.fetch_products()
    assert error.value.retryable is True
    assert error.value.retry_after == 120.0  # clamped, never the provider's 9999
    assert max(harness.time.sleeps, default=0) <= 30.0  # the client's own Retry-After cap
