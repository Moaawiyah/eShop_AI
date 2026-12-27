"""How much of the budgets is used, for the Watchdog (FR-PLAT-005, SHOP-090).

Reads counters with MGET only, so a read-only Redis user is enough. Providers that are not enabled
in the policy make no calls and are left out; a budget without a limit too.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.telemetry.catalog import REQUESTS_DAY, SPEND_DAY, SPEND_MONTH, TOKENS_DAY
from app.database.redis import RedisStore
from app.platform.gatekeeper.gatekeeper import Gatekeeper
from app.platform.gatekeeper.policy import Clock, GatekeeperConfig
from app.platform.gatekeeper.quota import request_day_key, spend_day_key, spend_month_key


@dataclass(frozen=True, slots=True)
class BudgetReading:
    provider: str
    budget: str  # a value of `catalog.BUDGETS`
    used: int
    limit: int


async def budget_readings(
    redis: RedisStore, config: GatekeeperConfig, model_provider: str, clock: Clock
) -> list[BudgetReading]:
    model = await Gatekeeper(redis, config, clock=clock).budget_use(model_provider)
    found = {
        (model_provider, TOKENS_DAY): (model.tokens, model.tokens_limit),
        (model_provider, SPEND_DAY): (model.cents, model.cents_limit),
    }
    now = clock()
    wanted: dict[tuple[str, str], tuple[str, int]] = {}
    for name, policy in config.registry.providers.items():
        if not policy.enabled:
            continue
        for budget, key, limit in (
            (REQUESTS_DAY, request_day_key(name, now), policy.requests_per_day),
            (SPEND_DAY, spend_day_key(name, now), policy.budget_cents_per_day),
            (SPEND_MONTH, spend_month_key(name, now), policy.budget_cents_per_month),
        ):
            if limit is not None and (name, budget) not in found:
                wanted[(name, budget)] = (key, limit)
    if wanted:
        values = await redis.client.mget([key for key, _ in wanted.values()])
        for (series, (_, limit)), value in zip(wanted.items(), values, strict=True):
            found[series] = (int(value or 0), limit)
    return [BudgetReading(*series, used, limit) for series, (used, limit) in found.items()]
