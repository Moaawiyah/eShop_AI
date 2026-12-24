"""Source columns of the import and the rules of the `realworld` profile (FR-IMP-026, 027)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.integrations.product_data.models import RawRow
from app.modules.catalog import ImportCategory, ImportDirectory
from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.import_models import ProductSource, ProductUpsert
from app.modules.catalog.profile import REALWORLD_PROFILE, SYNTHETIC_PROFILE, CatalogProfile
from app.modules.imports.validation import RowValidator, unknown_columns

SCHEMA = (AttributeRow(1, 1, "battery_hours", "Battery", "numeric", "h", True, True, 0),)
DIRECTORY = ImportDirectory({"audio": ImportCategory(1, "audio", SCHEMA)}, {})
PAGE = "https://maker.example.com/specs"
VERIFIED: dict[str, Any] = {
    "external_id": "rw-1",
    "name": "Vexel Strider 7",
    "brand": "Vexel",
    "category": "audio",
    "price_cents": 19_999,
    "status": "active",
    "source_name": "Vexel specifications",
    "source_url": PAGE,
    "verified_on": "2026-12-22",
    "spec.battery_hours": 30,
    "spec_source.battery_hours": PAGE,
}
PHOTO = {
    "image_url": "https://img.example.com/a.jpg",
    "image_license": "cc-by-4.0",
    "image_attribution": "Pat Example",
    "image_source_url": "https://commons.example.org/wiki/File:A.jpg",
}


def run(profile: CatalogProfile, **over: Any) -> ProductUpsert | dict[str, str]:
    validator = RowValidator("realworld", DIRECTORY, ("img.example.com",), profile)
    result = validator.validate(RawRow(row_number=1, values={**VERIFIED, **over}))
    return result if isinstance(result, ProductUpsert) else {str(i.field): i.reason for i in result}


def test_a_verified_product_is_active_without_a_photograph() -> None:
    result = run(REALWORLD_PROFILE)
    assert isinstance(result, ProductUpsert)
    assert (result.status, result.image) == ("active", None)
    assert result.provenance == ProductSource("Vexel specifications", PAGE, date(2026, 12, 22))
    assert result.specification_sources == {"battery_hours": PAGE}


def test_the_synthetic_profile_still_needs_an_image_for_an_active_product() -> None:
    assert run(SYNTHETIC_PROFILE) == {"image_url": "an active product needs an image"}


@pytest.mark.parametrize(
    ("change", "field", "reason"),
    [
        ({"source_url": None}, "source_url", "required together"),
        ({"source_name": ""}, "source_url", "required together"),
        ({"verified_on": "22/12/2026"}, "source_url", "date"),
        ({"source_url": "http://maker.example.com"}, "source_url", "https URL"),
        ({"source_url": "https://user:pw@maker.example.com/"}, "source_url", "https URL"),
        ({"source_url": "javascript:alert(1)"}, "source_url", "https URL"),
        ({"source_url": 'https://maker.example.com/"><script>'}, "source_url", "https URL"),
        ({"spec_source.battery_hours": None}, "spec_source", "no recorded source"),
        ({"spec_source.other": PAGE}, "spec_source", "no specification value"),
        ({**PHOTO, "image_source_url": None}, "image_url", "image_source_url"),
        ({**PHOTO, "image_license": None}, "image_url", "image_license"),
    ],
)
def test_an_unsourced_fact_or_photograph_is_a_row_error(
    change: dict[str, Any], field: str, reason: str
) -> None:
    result = run(REALWORLD_PROFILE, **change)
    assert isinstance(result, dict)
    assert reason in result[field]


def test_a_credited_photograph_is_accepted() -> None:
    result = run(REALWORLD_PROFILE, **PHOTO)
    assert isinstance(result, ProductUpsert)
    assert result.image is not None
    assert result.image.source_page_url == PHOTO["image_source_url"]


def test_sources_are_optional_for_ordinary_files_and_never_unknown_columns() -> None:
    columns = ("source_name", "source_url", "verified_on")
    plain = dict.fromkeys(columns) | {"spec_source.battery_hours": None, "status": "draft"}
    result = run(SYNTHETIC_PROFILE, **plain)
    assert isinstance(result, ProductUpsert)
    assert (result.provenance, result.specification_sources) == (None, {})
    assert unknown_columns([*VERIFIED, *PHOTO, "colour"]) == ["colour"]
