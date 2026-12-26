"""Short Redis network faults are still survived by the bounded retry policy (vale2e-01)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore, redis_key
from tests.redis_fault_proxy import FaultProxy, fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]

KEY = redis_key("test", "hiccup")


@pytest.fixture
async def proxied(database_settings: Settings) -> AsyncIterator[tuple[FaultProxy, RedisStore]]:
    upstream = (database_settings.redis_host, database_settings.redis_port)
    async with fault_proxy(upstream) as proxy:
        store = RedisStore(
            database_settings.model_copy(
                update={"redis_host": "127.0.0.1", "redis_port": proxy.port}
            )
        )
        await store.client.set(KEY, b"1", ex=60)
        yield proxy, store
        await store.close()


async def test_dropped_connections_are_replaced(proxied: tuple[FaultProxy, RedisStore]) -> None:
    proxy, store = proxied
    proxy.cut_all()
    assert await store.client.get(KEY) == b"1"


async def test_one_lost_request_is_retried(proxied: tuple[FaultProxy, RedisStore]) -> None:
    proxy, store = proxied
    proxy.stall_next = True
    assert await store.client.get(KEY) == b"1"
    assert proxy.stall_next is False
