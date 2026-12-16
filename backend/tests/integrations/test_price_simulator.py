"""The seeded price simulator and the approval threshold rule (SHOP-059, FR-IMP-010..013)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.integrations.errors import InvalidResponse
from app.integrations.product_data.models import PriceRecord
from app.integrations.product_data.simulator import SimulatedPriceSource
from app.modules.imports.price_sync import change_pct, needs_approval, parse_slot
from app.platform.jobs import PermanentJobError

pytestmark = pytest.mark.anyio
SLOT = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
BASELINE = [PriceRecord(external_id=f"SKU-{n}", price_cents=10_000 + n * 137) for n in range(60)]


async def prices(seed: int = 1, slot: datetime = SLOT) -> list[PriceRecord]:
    return list(await SimulatedPriceSource(seed, slot, BASELINE).fetch_prices())


async def test_same_seed_and_slot_give_the_same_prices() -> None:
    assert await prices() == await prices()


async def test_another_seed_or_slot_gives_other_prices() -> None:
    first = [r.price_cents for r in await prices()]
    assert first != [r.price_cents for r in await prices(seed=2)]
    assert first != [r.price_cents for r in await prices(slot=SLOT + timedelta(hours=1))]


async def test_prices_are_integer_cents_labelled_simulated_and_bounded() -> None:
    records = await prices()
    assert len(records) == len(BASELINE)
    assert all(isinstance(r.price_cents, int) and r.simulated for r in records)
    for before, after in zip(BASELINE, records, strict=True):
        assert before.external_id == after.external_id
        assert abs(after.price_cents - before.price_cents) * 100 <= 50 * before.price_cents + 100


async def test_every_slot_has_a_large_move_and_small_ones_stay_small() -> None:
    for hour in range(5):
        records = await prices(slot=SLOT + timedelta(hours=hour))
        moves = [
            abs(a.price_cents - b.price_cents) * 100 / b.price_cents
            for b, a in zip(BASELINE, records, strict=True)
        ]
        assert any(move > 30 for move in moves)
        assert any(move <= 5.01 for move in moves)


async def test_the_simulator_has_no_products_and_parses_no_files() -> None:
    source = SimulatedPriceSource(1, SLOT, [])
    assert await source.fetch_products() == []
    assert await source.fetch_prices() == []
    with pytest.raises(InvalidResponse):
        source.parse_file("x.csv", b"")


@pytest.mark.parametrize(
    ("old", "new", "held"),
    [
        (10_000, 13_000, False),  # exactly +30% applies
        (10_000, 7_000, False),  # exactly -30% applies
        (10_000, 13_001, True),
        (10_000, 6_999, True),
        (10_000, 10_000, False),
        (0, 5, True),  # no base to compare with: never auto-applied
    ],
)
def test_threshold_boundary(old: int, new: int, held: bool) -> None:
    assert needs_approval(old, new, 30) is held


def test_change_pct_is_signed_with_two_decimals() -> None:
    assert change_pct(10_000, 13_333) == Decimal("33.33")
    assert change_pct(10_000, 7_000) == Decimal("-30.00")
    assert change_pct(0, 5) == Decimal("100.00")


def test_parse_slot_requires_an_iso_time() -> None:
    assert parse_slot("2026-12-16T12:00:00").tzinfo is not None
    for bad in ("nope", 5, None):
        with pytest.raises(PermanentJobError):
            parse_slot(bad)
