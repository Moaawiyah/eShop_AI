"""Price synchronization settings (SHOP-059, FR-IMP-010..013, FR-PLAT-008).

The schedule is off by default (ADR-0017). The only source is the seeded price simulator:
internal, deterministic and labelled simulated; no external call is made.

`PRICE_SYNC_PRODUCT_STATUSES` (default `active`) says which product statuses a run may reprice, for
the scheduled and the manual run alike. `draft` can be listed explicitly; `archived` is refused at
start-up: an archived product is retired from sale, so repricing it only writes meaningless
history, and a restore is a deliberate act that reviews the price.
"""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

SYNCABLE_STATUSES = ("draft", "active")  # mirrors `catalog.SYNCABLE_STATUSES`


class PriceSyncSettings(BaseSettings):
    schedule_price_sync_enabled: bool = False
    schedule_price_sync_interval_seconds: int = Field(default=3600, ge=60, le=604_800)
    # A change larger than this share of the current price is held for approval (default 30%).
    price_sync_threshold_percent: int = Field(default=30, ge=1, le=100)
    # Comma-separated product sources to reprice; empty means every source.
    price_sync_sources: str = Field(default="", max_length=500)
    # Comma-separated product statuses to reprice; only active products by default.
    price_sync_product_statuses: str = Field(default="active", max_length=50)
    # Seed of the simulator: the same seed and slot give the same prices.
    price_simulator_seed: int = Field(default=20_260_101, ge=0, le=2**31)
    # "Run now" requests inside one window share a slot, so they run once.
    price_sync_manual_window_seconds: int = Field(default=300, ge=60, le=86_400)

    @field_validator("price_sync_product_statuses")
    @classmethod
    def _valid_statuses(cls, value: str) -> str:
        items = [s.strip().lower() for s in value.split(",") if s.strip()]
        if not items:
            raise ValueError("PRICE_SYNC_PRODUCT_STATUSES needs at least one status")
        bad = sorted(set(items) - set(SYNCABLE_STATUSES))
        if bad:
            raise ValueError(
                f"PRICE_SYNC_PRODUCT_STATUSES allows only {', '.join(SYNCABLE_STATUSES)}; "
                f"got {', '.join(bad)}"
            )
        return ",".join(dict.fromkeys(items))

    @property
    def price_sync_status_list(self) -> list[str]:
        return self.price_sync_product_statuses.split(",")

    @property
    def price_sync_source_list(self) -> list[str]:
        return [s.strip() for s in self.price_sync_sources.split(",") if s.strip()]
