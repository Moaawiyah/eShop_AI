"""One span per Redis command or pipeline, inside a recorded trace only (SHOP-088).

It holds the command name and the time, never keys or values: keys contain hashed identifiers.
"""

from __future__ import annotations

import re
from typing import Any

from redis.asyncio import Redis
from redis.asyncio.client import Pipeline

from app.core.telemetry import tracing

_COMMAND = re.compile(r"[A-Z]{2,20}")


def _command(args: tuple[Any, ...]) -> str:
    word = str(args[0]).split(" ", 1)[0].upper() if args else ""
    return word if _COMMAND.fullmatch(word) else "OTHER"


class TracedPipeline(Pipeline):
    async def execute(self, raise_on_error: bool = True) -> list[Any]:
        with tracing.span("redis PIPELINE", db_system="redis", operation="PIPELINE"):
            result: list[Any] = await super().execute(raise_on_error)
            return result


class TracedRedis(Redis):
    async def execute_command(self, *args: Any, **options: Any) -> Any:
        name = _command(args)
        with tracing.span(f"redis {name}", db_system="redis", operation=name):
            return await super().execute_command(*args, **options)  # type: ignore[no-untyped-call]

    def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> Pipeline:
        return TracedPipeline(
            self.connection_pool, self.response_callbacks, transaction, shard_hint
        )
