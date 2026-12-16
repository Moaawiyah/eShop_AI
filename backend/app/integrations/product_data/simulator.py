"""Seeded price simulator: a deterministic `product_data` price source (SHOP-059, ADR-0017).

The simulator is internal. It makes no network call, so it is not routed through the
Gatekeeper (which guards outbound provider calls only). Its prices are SIMULATED: every
record carries `simulated=True` and must never be presented as market data.

Given the same `seed`, `slot` and baseline it returns the same prices. Each product moves from
its baseline by a bounded step (at most `max_step_bps`, 5% by default); a small share of
products make a large move (31% to 50%) so approvals can be demonstrated, and every slot has
at least one such move. Hashing is SHA-256 over integers; money stays integer cents.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime

from app.integrations.errors import InvalidResponse
from app.integrations.product_data.models import ParsedFile, PriceRecord, ProductRecord

BPS = 10_000
SPIKE_MIN_BPS = 3_100
SPIKE_SPAN_BPS = 1_900  # spikes reach 5,000 bps (50%)
MIN_PRICE_CENTS = 100


def _draw(seed: int, slot: datetime, key: str) -> tuple[float, float, bool]:
    """Three deterministic values for one product and slot: two in [0, 1) and a sign bit."""
    digest = hashlib.sha256(f"{seed}|{int(slot.timestamp())}|{key}".encode()).digest()
    first = int.from_bytes(digest[:4], "big") / 2**32
    second = int.from_bytes(digest[4:8], "big") / 2**32
    return first, second, bool(digest[8] & 1)


class SimulatedPriceSource:
    name = "simulator"

    def __init__(
        self,
        seed: int,
        slot: datetime,
        baseline: Sequence[PriceRecord],
        *,
        max_step_bps: int = 500,
        spike_share: float = 0.1,
    ) -> None:
        self._seed = seed
        self._slot = slot
        self._baseline = tuple(baseline)
        self._max_step = max_step_bps
        self._spike_share = spike_share

    async def fetch_products(self) -> Sequence[ProductRecord]:
        return []  # the simulator supplies prices only

    async def fetch_prices(self) -> Sequence[PriceRecord]:
        draws = {
            r.external_id: _draw(self._seed, self._slot, r.external_id) for r in self._baseline
        }
        forced = min(draws, key=lambda key: (draws[key][1], key), default=None)
        return [
            PriceRecord(
                external_id=record.external_id,
                price_cents=self._price(
                    record.price_cents,
                    draws[record.external_id],
                    spike=draws[record.external_id][1] < self._spike_share
                    or record.external_id == forced,
                ),
                observed_at=self._slot,
                simulated=True,
            )
            for record in self._baseline
        ]

    def _price(self, base: int, draw: tuple[float, float, bool], *, spike: bool) -> int:
        magnitude, _, negative = draw
        if spike:
            bps = SPIKE_MIN_BPS + int(magnitude * SPIKE_SPAN_BPS)
            bps = -bps if negative else bps
        else:
            bps = int(magnitude * (2 * self._max_step + 1)) - self._max_step
        moved = (base * (BPS + bps) + BPS // 2) // BPS
        return max(moved, min(base, MIN_PRICE_CENTS)) if base else 0

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        raise InvalidResponse("The price simulator does not parse files.")
