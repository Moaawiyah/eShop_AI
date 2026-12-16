"""Guard around one token/cents reservation: settle once, release on any other exit."""

from __future__ import annotations

import asyncio
from types import TracebackType
from typing import TYPE_CHECKING

from app.platform.outbound_policy import Decision

if TYPE_CHECKING:
    from app.platform.gatekeeper.budget import TokenScope
    from app.platform.gatekeeper.gatekeeper import Gatekeeper


class TokenReservation:
    """`decision` is the Gatekeeper's answer; only an allowed reservation holds anything.

    `settle` records the actual usage once. If the block ends without it (an exception or a
    cancelled task) the reservation is released, shielded so a cancellation cannot leak it.
    """

    def __init__(
        self,
        gatekeeper: Gatekeeper,
        scope: TokenScope,
        decision: Decision,
        tokens: int,
        cents: int,
        reserved_at: float,
    ) -> None:
        self.decision = decision
        self._gatekeeper = gatekeeper
        self._scope = scope
        self._tokens = tokens
        self._cents = cents
        self._reserved_at = reserved_at
        self._done = not decision.allowed  # nothing held after a denial

    async def settle(self, actual_tokens: int, actual_cents: int = 0) -> None:
        if self._done:
            return
        self._done = True
        await self._gatekeeper.settle_at(
            self._scope, actual_tokens, self._tokens, actual_cents, self._cents, self._reserved_at
        )

    async def release(self) -> None:
        await self.settle(0, 0)

    async def __aenter__(self) -> TokenReservation:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if not self._done:
            await asyncio.shield(self.release())
