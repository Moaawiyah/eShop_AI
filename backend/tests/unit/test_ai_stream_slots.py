"""Stream slots fail open when Redis is unavailable (the other assistant limits do too)."""

from __future__ import annotations

from typing import Any

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.modules.ai.stream_slots import StreamCaps, StreamSlots

pytestmark = pytest.mark.anyio


class DownRedis:
    def register_script(self, _source: str) -> Any:
        async def call(**_: Any) -> Any:
            raise RedisConnectionError("down")

        return call


async def test_a_redis_outage_neither_blocks_a_stream_nor_breaks_its_release(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("WARNING")
    slots = StreamSlots(DownRedis(), StreamCaps(2, 4, 180))  # type: ignore[arg-type]
    slot = await slots.acquire("session", "address")
    await slot.release()
    await slots.give_back(
        ["eshop:ai:streams:x", "eshop:ai:streams:y"], "slot"
    )  # a release failure is only logged
    assert "not limiting" in caplog.text
    assert "expires" in caplog.text
