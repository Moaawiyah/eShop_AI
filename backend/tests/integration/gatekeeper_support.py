"""Helpers for Gatekeeper tests: injected clock, unique providers, config builders."""

from __future__ import annotations

import secrets

from app.core.settings_gatekeeper import ProviderPolicy
from app.database.redis import RedisStore
from app.platform.gatekeeper import (
    Gatekeeper,
    GatekeeperConfig,
    PolicyRegistry,
    TokenLimits,
    TokenPrices,
)
from app.platform.gatekeeper.fallback import FallbackKind

START = 1_893_456_000.0  # 2030-01-01T00:00:00Z


class Clock:
    def __init__(self, now: float = START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def unique_provider() -> str:
    return f"p{secrets.token_hex(5)}"


def make_policy(**values: object) -> ProviderPolicy:
    values.setdefault("enabled", True)
    return ProviderPolicy(**values)  # type: ignore[arg-type]


def make_gatekeeper(
    redis: RedisStore,
    providers: dict[str, ProviderPolicy],
    *,
    clock: Clock | None = None,
    external: bool = True,
    external_llm: bool = False,
    tokens: TokenLimits | None = None,
    prices: TokenPrices | None = None,
    slot_ttl: int = 60,
) -> Gatekeeper:
    config = GatekeeperConfig(
        registry=PolicyRegistry(providers),
        external_sources_enabled=external,
        external_llm_enabled=external_llm,
        prices=TokenPrices(1, 1) if prices is None else prices,
        slot_ttl_seconds=slot_ttl,
        tokens=tokens or TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE, 1000, 100_000),
    )
    return Gatekeeper(redis, config, clock=clock or Clock())
