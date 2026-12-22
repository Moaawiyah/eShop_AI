"""The manifest accepts only sourced, quoted, distinct products (FR-IMP-026, 027, 030)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.integrations.product_data.realworld import (
    ManifestError,
    import_document,
    load_manifest,
    simulated_price_cents,
    simulated_stock,
)
from app.integrations.product_data.realworld.evidence import quote_states
from app.integrations.product_data.realworld.licences import attribution, licence_id
from app.integrations.product_data.realworld.simulation import (
    BANDS_USD,
    TIER_FACTS,
    simulated_tier,
)
from app.modules.catalog.demo_data import load_demo_categories
from app.realworld_collect import write_manifest
from tests.unit.realworld_records import document, fact, photograph, record


def load(tmp_path: Path, *records: dict[str, Any]) -> Any:
    (tmp_path / "a.json").write_text(json.dumps(document(*records)), "utf-8")
    return load_manifest(tmp_path)


@pytest.mark.parametrize(
    ("value", "quote", "expected"),
    [
        (Decimal("7450"), "Sequential Read 7,450 MB/s", True),
        (Decimal("23.8"), "Diagonal 23.8 in", True),
        (Decimal("23.8"), "Skærm 23,8 tommer", True),
        (Decimal("30"), "Up to 40 hours", False),
        (Decimal("5"), "Bluetooth 5.3", False),
        ("3840 x 2160", "4K Ultra HD (3,840 x 2,160)", True),
        ("IPS", "Panel type: VA", False),
        (True, "Bluetooth", False),
    ],
)
def test_a_quote_must_state_the_value(value: Any, quote: str, expected: bool) -> None:
    assert quote_states(value, quote) is expected


def test_a_verified_record_loads_and_survives_a_round_trip(tmp_path: Path) -> None:
    manifest = load(tmp_path, record(specs={"weight_g": fact(5.3, "Weight 5.3 g")}))
    write_manifest(tmp_path / "a.json", manifest.products)
    assert load_manifest(tmp_path) == manifest
    assert '"value": 5.3' in (tmp_path / "a.json").read_text("utf-8")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"specs": {"battery_hours": fact(35, "up to 30 hours")}}, "does not state the value"),
        ({"specs": {"wireless": fact(True, "Bluetooth")}}, "does not state the value"),
        ({"specs": {}}, "at least one verified"),
        ({"specs": {"a": {"value": 1, "quote": "1"}}}, "source_url"),
        ({"specs": {"a": fact(1, "1", source_url="http://maker.example.com")}}, "source_url"),
        ({"source": None}, "source"),
        ({"photograph": photograph(license="cc-by-nc-4.0")}, "licence is not permitted"),
        ({"photograph": photograph(review="ok")}, "review"),
        ({"gtin": "12-34"}, "gtin"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_an_unsupported_record_is_refused(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ManifestError, match=message):
        load(tmp_path, record(**change))


@pytest.mark.parametrize(
    ("second", "message"),
    [
        (record("STRIDER-7", external_id="rw-vexel-other"), "same brand and model"),
        (record("Other"), None),
        (record("Other", external_id="rw-vexel-strider-7"), "same external_id"),
    ],
)
def test_variants_of_one_model_are_one_product(
    tmp_path: Path, second: dict[str, Any], message: str | None
) -> None:
    if message is None:
        assert len(load(tmp_path, record(), second).products) == 2
        return
    with pytest.raises(ManifestError, match=message):
        load(tmp_path, record(), second)


def test_gtin_and_photograph_identify_one_product(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="same GTIN"):
        load(tmp_path, record(gtin="4006381333931"), record("B", gtin="04006381333931"))
    with pytest.raises(ManifestError, match="same photograph"):
        load(tmp_path, record(photograph=photograph()), record("B", photograph=photograph()))


def test_missing_or_broken_files_are_reported(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="no manifest files"):
        load_manifest(tmp_path)
    (tmp_path / "a.json").write_text("{", "utf-8")
    with pytest.raises(ManifestError, match="not valid JSON"):
        load_manifest(tmp_path)


def test_the_import_row_carries_sources_credit_and_a_simulated_price(tmp_path: Path) -> None:
    manifest = load(tmp_path, record(photograph=photograph()), record("B"))
    first, second = import_document(manifest)["products"]
    assert first["status"] == second["status"] == "active"
    assert first["sku"].startswith("RW-")
    assert first["sku"] != second["sku"]
    assert (first["spec.battery_hours"], first["spec.wireless"]) == (30, True)
    assert first["spec_source.battery_hours"] == record()["specs"]["battery_hours"]["source_url"]
    assert first["verified_on"] == "2026-12-22"
    assert first["image_attribution"] == "Pat Example / CC BY 4.0, via Wikimedia Commons"
    assert first["image_source_url"].endswith("File:Photo.jpg")
    assert "image_url" not in second  # no photograph is never replaced by something else
    assert "gtin" not in second


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("CC BY-SA 4.0", "cc-by-sa-4.0"),
        ("CC BY 2.0", "cc-by-2.0"),
        ("CC0", "cc0-1.0"),
        ("Public domain", "public-domain"),
        ("CC BY-NC 4.0", None),
        ("CC BY-SA 3.0 de", None),
        ("GFDL", None),
        ("", None),
    ],
)
def test_only_permitted_licences_have_an_identifier(name: str, expected: str | None) -> None:
    assert licence_id(name) == expected


def test_the_credit_names_author_and_licence() -> None:
    assert attribution("A", "cc0-1.0") == "A / CC0 1.0, via Wikimedia Commons"


def test_simulated_prices_are_stable_inside_their_band() -> None:
    for tier in range(1, 6):
        price = simulated_price_cents("rw-vexel-a", "tablets", tier)
        assert price == simulated_price_cents("rw-vexel-a", "tablets", tier)
        assert 159_99 <= price <= 1200_99
        assert price % 100 == 99
    low, high = (simulated_price_cents("rw-vexel-a", "tablets", tier) for tier in (1, 5))
    assert low < high


@pytest.mark.parametrize(
    ("category", "facts", "tier"),
    [
        ("smartphones", {"release_year": "2018"}, 1),
        ("smartphones", {"release_year": "2019"}, 2),
        ("smartphones", {"release_year": "2026"}, 5),
        ("processors", {"cores": Decimal(8)}, 3),
        ("graphics-cards", {"memory_gb": Decimal(24), "shading_units": Decimal(900)}, 5),
        ("graphics-cards", {"shading_units": Decimal(900)}, 1),
        ("monitors", {"screen_size_in": Decimal("21.5")}, 1),
        ("smartphones", {"weight_g": Decimal(168)}, 3),
        ("mice", {"wireless": True}, 3),
    ],
)
def test_the_simulated_tier_follows_verified_facts(
    category: str, facts: dict[str, Any], tier: int
) -> None:
    assert simulated_tier(category, facts) == tier


def test_every_tier_rule_uses_a_category_with_a_price_band() -> None:
    assert set(TIER_FACTS) <= set(BANDS_USD)
    assert all(len(starts) == 4 for rules in TIER_FACTS.values() for _, starts in rules)


def test_every_price_band_belongs_to_a_category() -> None:
    assert set(BANDS_USD) <= {c.slug for c in load_demo_categories()}


def test_simulated_stock_covers_every_availability_and_is_stable() -> None:
    levels = [simulated_stock(f"rw-vexel-{n}") for n in range(400)]
    assert levels == [simulated_stock(f"rw-vexel-{n}") for n in range(400)]
    assert min(levels) == 0
    assert any(0 < level <= 5 for level in levels)
    assert max(levels) > 50
