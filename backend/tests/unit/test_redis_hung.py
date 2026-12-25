"""The Redis client gives up on a server that accepts and never answers (vale2e-01)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

import pytest
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.settings import Settings
from app.database.redis import RedisStore
from tests.redis_fault_proxy import fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]

# Two attempts of the 2 s socket timeout plus the backoff is 4.25 s. The library's default
# policy took about 26 s, so the margin is wide on both sides.
BOUND_SECONDS = 7.0


async def _script(store: RedisStore) -> object:
    return await store.client.register_script("return 1")()


async def _pipeline(store: RedisStore) -> object:
    async with store.client.pipeline(transaction=True) as pipe:
        pipe.get("eshop:test:hung")
        return await pipe.execute()


async def _watch(store: RedisStore) -> object:
    async with store.client.pipeline(transaction=True) as pipe:
        return await pipe.watch("eshop:test:hung")


@pytest.mark.parametrize(
    "call",
    [lambda store: store.client.get("eshop:test:hung"), _script, _pipeline, _watch],
    ids=["command", "script", "pipeline", "watch"],
)
async def test_a_hung_server_fails_each_kind_of_call_within_the_bound(
    call: Callable[[RedisStore], Awaitable[object]],
) -> None:
    async with fault_proxy() as server:
        store = RedisStore(Settings(redis_host="127.0.0.1", redis_port=server.port))
        started = time.monotonic()
        with pytest.raises(RedisTimeoutError):
            await call(store)
        elapsed = time.monotonic() - started
        await store.close()
    assert elapsed < BOUND_SECONDS
    assert server.accepted <= 2  # the first attempt and one retry
