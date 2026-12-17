"""Progress of a turn for streaming (SHOP-071): fixed stage labels, never content.

The graph reports the stage it is entering; the stream turns that into `status` events. A
stage is a label from `STAGES`, derived from the node name only: no model output, user text or
product data can reach it.
"""

from __future__ import annotations

import asyncio
from typing import Final, Literal, get_args

Stage = Literal["understanding", "searching", "comparing", "writing"]
STAGES: Final = get_args(Stage)
# Graph node -> stage; nodes not listed (ranking, validation, composition) report nothing.
NODE_STAGES: Final[dict[str, Stage]] = {
    "guard": "understanding",
    "parse_intent": "understanding",
    "search": "searching",
    "compare": "comparing",
    "explain": "writing",
    "explain_spec": "writing",
}
CLIENT_DISCONNECT = "client_disconnect"


class TurnProgress:
    """A queue of stage changes (consecutive duplicates dropped) closed when the turn ends.
    `cancel_reason` is a metadata label for telemetry, set by whoever cancels the turn."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Stage | None] = asyncio.Queue()
        self._last: Stage | None = None
        self.cancel_reason = CLIENT_DISCONNECT

    def enter(self, stage: Stage) -> None:
        if stage != self._last:
            self._last = stage
            self._queue.put_nowait(stage)

    def close(self) -> None:
        self._queue.put_nowait(None)

    async def next(self) -> Stage | None:
        """The next stage, or None once the turn has ended."""
        return await self._queue.get()
