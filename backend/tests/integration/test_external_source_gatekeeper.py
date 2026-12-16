"""External source with the real Gatekeeper and Redis cache (AC-046, FR-IMP-018/019).

Recorded fixtures behind a mock transport: no network. Each test uses a unique provider
name so quota counters and cache keys never collide with other tests or runs.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from redis.exceptions import RedisError

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.integrations.errors import PolicyDeniedError
from app.integrations.product_data.external import RedisResponseCache
from app.integrations.product_data.external.cache import cache_key
from app.integrations.product_data.fixture_source import FixtureProductSource
from tests.integration.gatekeeper_support import make_gatekeeper, make_policy, unique_provider
from tests.integrations.external_support import BASE_URL, recorded_handler
from tests.integrations.support import make_harness

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


def build(
    redis: RedisStore, name: str, *, ttl: int = 0, external: bool = True, **policy: object
) -> tuple[FixtureProductSource, list[object]]:
    gate = make_gatekeeper(redis, {name: make_policy(**policy)}, external=external)
    harness = make_harness(recorded_handler, policy=gate)  # type: ignore[arg-type]
    source = FixtureProductSource(
        http=harness.client,
        cache=RedisResponseCache(redis.client, ttl),
        base_url=BASE_URL,
    )
    source.name = name
    return source, harness.requests  # type: ignore[return-value]


async def test_redis_cache_stores_validated_pages_under_the_cache_prefix_with_a_ttl(
    redis: RedisStore,
) -> None:
    name = unique_provider()
    source, requests = build(redis, name, ttl=120)
    await source.fetch_products()
    stored = await redis.client.get(cache_key(name, "fetch_products:"))
    assert stored is not None
    assert cache_key(name, "x").startswith("eshop:cache:")
    assert 0 < await redis.client.ttl(cache_key(name, "fetch_products:")) <= 120
    await source.fetch_products()
    assert len(requests) == 3  # second run served entirely from Redis


async def test_ttl_zero_disables_the_redis_cache(redis: RedisStore) -> None:
    source, requests = build(redis, unique_provider(), ttl=0)
    await source.fetch_prices()
    await source.fetch_prices()
    assert len(requests) == 6


async def test_cache_errors_are_misses_not_failures() -> None:
    class Broken:
        async def get(self, key: str) -> None:
            raise RedisError("down")

        async def set(self, *args: object, **kwargs: object) -> None:
            raise RedisError("down")

    cache = RedisResponseCache(Broken(), 60)  # type: ignore[arg-type]
    assert await cache.get("s", "k") is None
    await cache.set("s", "k", b"v")  # swallowed


async def test_quota_exhaustion_denies_with_zero_requests_but_cache_hits_stay_free(
    redis: RedisStore,
) -> None:
    name = unique_provider()
    source, requests = build(redis, name, ttl=0, requests_per_minute=3)
    await source.fetch_products()  # three pages use the whole minute quota
    assert len(requests) == 3
    with pytest.raises(PolicyDeniedError) as denied:
        await source.fetch_products()
    assert denied.value.reason == "quota_minute_exhausted"
    assert denied.value.retry_after is not None
    assert len(requests) == 3  # no further request

    cached_name = unique_provider()
    cached, cached_requests = build(redis, cached_name, ttl=60, requests_per_minute=3)
    first = await cached.fetch_products()
    assert await cached.fetch_products() == first  # quota is spent, cache still answers
    assert await cached.fetch_products() == first
    assert len(cached_requests) == 3


async def test_flag_off_denies_with_zero_requests(redis: RedisStore) -> None:
    source, requests = build(redis, unique_provider(), external=False)
    with pytest.raises(PolicyDeniedError) as denied:
        await source.fetch_products()
    assert denied.value.reason == "external_sources_disabled"
    assert requests == []


async def test_provider_disabled_or_unknown_denies_with_zero_requests(redis: RedisStore) -> None:
    source, requests = build(redis, unique_provider(), enabled=False)
    with pytest.raises(PolicyDeniedError) as disabled:
        await source.fetch_prices()
    assert disabled.value.reason == "provider_disabled"
    source.name = unique_provider()  # no policy registered under this name
    with pytest.raises(PolicyDeniedError) as unknown:
        await source.fetch_prices()
    assert unknown.value.reason == "provider_unknown"
    assert requests == []
