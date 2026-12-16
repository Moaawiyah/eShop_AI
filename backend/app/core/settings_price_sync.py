"""Price synchronization settings (SHOP-059, FR-IMP-010..013, FR-PLAT-008).

The schedule is off by default (ADR-0017). The only source is the seeded price simulator:
internal, deterministic and labelled simulated; no external call is made.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings


class PriceSyncSettings(BaseSettings):
    schedule_price_sync_enabled: bool = False
    schedule_price_sync_interval_seconds: int = Field(default=3600, ge=60, le=604_800)
    # A change larger than this share of the current price is held for approval (default 30%).
    price_sync_threshold_percent: int = Field(default=30, ge=1, le=100)
    # Comma-separated product sources to reprice; empty means every non-archived product.
    price_sync_sources: str = Field(default="", max_length=500)
    # Seed of the simulator: the same seed and slot give the same prices.
    price_simulator_seed: int = Field(default=20_260_101, ge=0, le=2**31)
    # "Run now" requests inside one window share a slot, so they run once.
    price_sync_manual_window_seconds: int = Field(default=300, ge=60, le=86_400)

    @property
    def price_sync_source_list(self) -> list[str]:
        return [s.strip() for s in self.price_sync_sources.split(",") if s.strip()]
