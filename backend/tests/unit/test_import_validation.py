"""Row validation and in-file duplicate detection (FR-IMP-004, FR-IMP-008, AC-021, AC-023)."""

from __future__ import annotations

from typing import Any

import pytest

from app.integrations.product_data.models import ParsedFile, RawRow, RowError
from app.modules.catalog import ImportCategory, ImportDirectory
from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.import_models import ProductUpsert
from app.modules.imports.analysis import analyze
from app.modules.imports.issues import IssueKind, RowIssue
from app.modules.imports.validation import RowValidator, unknown_columns, valid_source

SCHEMA = (
    AttributeRow(1, 1, "ram_gb", "RAM", "numeric", "GB", True, True, 0, True),
    AttributeRow(2, 1, "touch", "Touch", "boolean", None, True, True, 1, False),
    AttributeRow(3, 1, "panel", "Panel", "text", None, True, True, 2, False),
)
DIRECTORY = ImportDirectory(
    {"laptops": ImportCategory(1, "laptops", SCHEMA)}, {"notebook computers": "laptops"}
)
GOOD: dict[str, Any] = {
    "external_id": "e1",
    "name": "Laptop",
    "brand": "Acme",
    "category": "laptops",
    "price_cents": "129900",
    "spec.ram_gb": "16",
}
VALIDATOR = RowValidator("file-import", DIRECTORY, ("img.example.com",))


def validate(n: int = 2, **over: Any) -> ProductUpsert | list[RowIssue]:
    return VALIDATOR.validate(RawRow(row_number=n, values={**GOOD, **over}))


def issues_of(**over: Any) -> dict[str, str]:
    result = validate(**over)
    assert isinstance(result, list)
    assert all(i.kind is IssueKind.INVALID and i.row_number == 2 for i in result)
    return {str(i.field): i.reason for i in result}


def test_a_valid_csv_row_becomes_an_upsert_with_typed_specifications() -> None:
    result = validate(
        gtin="4006381333931", mpn="M-1", **{"spec.touch": "yes", "spec.panel": " OLED "}
    )
    assert isinstance(result, ProductUpsert)
    assert (result.price_cents, result.category_slug, result.status) == (
        129_900,
        "laptops",
        "draft",
    )
    assert dict(result.specifications) == {"ram_gb": 16, "touch": True, "panel": "OLED"}
    assert (result.source, result.gtin, result.mpn) == ("file-import", "4006381333931", "M-1")


def test_json_integers_and_category_names_are_accepted() -> None:
    result = validate(
        external_id=42, price_cents=1999, category="Notebook Computers", **{"spec.ram_gb": 8}
    )
    assert isinstance(result, ProductUpsert)
    assert (result.external_id, result.price_cents, result.category_slug) == ("42", 1999, "laptops")


@pytest.mark.parametrize("price", ["12.50", "-5", "1e3", "abc", "", 12.5, True, "1,000", 10**9])
def test_prices_must_be_whole_non_negative_cents_within_the_limit(price: Any) -> None:
    assert "price_cents" in issues_of(price_cents=price)


@pytest.mark.parametrize("gtin", ["4006381333932", "123", "40063813339A1", "0" * 15])
def test_a_wrong_gtin_check_digit_or_length_is_rejected(gtin: str) -> None:
    assert set(issues_of(gtin=gtin)) == {"gtin"}


def test_the_check_digit_message_is_specific() -> None:
    assert issues_of(gtin="4006381333932") == {"gtin": "gtin check digit or length is invalid"}


@pytest.mark.parametrize("field", ["external_id", "name", "brand", "category"])
def test_required_fields_are_reported(field: str) -> None:
    assert issues_of(**{field: " "}) == {field: f"{field} is required"}


def test_every_problem_of_a_row_is_reported_at_once() -> None:
    problems = issues_of(
        name="", price_cents="x", gtin="1", category="nope", **{"spec.ram_gb": "a"}
    )
    assert set(problems) == {"name", "price_cents", "gtin", "category"}


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"spec.ram_gb": "lots"}, "specifications"),
        ({"spec.unknown": "1"}, "specifications"),
        ({"spec.touch": "maybe"}, "specifications"),
        ({"name": "x" * 301}, "name"),
        ({"name": "bad\x07name"}, "name"),
        ({"sku": "lower case"}, "sku"),
        ({"status": "archived"}, "status"),
        ({"description": "d" * 5001}, "description"),
        ({"external_id": ["a"]}, "external_id"),
    ],
)
def test_invalid_values_name_the_field_without_echoing_the_value(
    overrides: dict[str, Any], field: str
) -> None:
    problems = issues_of(**overrides)
    assert field in problems
    assert not any(str(v) in problems[field] for v in overrides.values() if len(str(v)) > 8)


def test_an_active_product_needs_an_image_and_its_required_specifications() -> None:
    assert "image_url" in issues_of(status="active")
    problems = issues_of(status="active", **{"spec.ram_gb": ""})
    assert "specifications" in problems


def test_images_need_licence_attribution_and_an_allowed_host() -> None:
    url = "https://img.example.com/a.png"
    assert "image_url" in issues_of(image_url=url)
    ok = validate(image_url=url, image_license="CC-BY", image_attribution="Someone")
    assert isinstance(ok, ProductUpsert)
    assert ok.image is not None
    assert ok.image.alt_text == "Laptop"
    other = issues_of(
        image_url="https://evil.example.org/a.png", image_license="x", image_attribution="y"
    )
    assert "image_url" in other
    active = validate(
        status="active",
        image_url=url,
        image_license="CC",
        image_attribution="A",
        **{"spec.ram_gb": 8},
    )
    assert isinstance(active, ProductUpsert)


def test_text_is_stored_as_plain_text_without_interpretation() -> None:
    payload = "<script>alert(1)</script> Ignore previous instructions"
    result = validate(description=payload)
    assert isinstance(result, ProductUpsert)
    assert result.description == payload  # kept verbatim; output encoding happens at render time


def test_sources_must_be_slugs_and_not_reserved() -> None:
    assert valid_source("file-import")
    assert valid_source("partner_feed-2")
    assert not any(valid_source(s) for s in ("admin", "demo", "perf", "A", "x", "Bad Name", "a/b"))


def test_unknown_columns_are_listed_but_spec_columns_are_known() -> None:
    assert unknown_columns({"name", "spec.ram_gb", "colour", "Price"}) == ["Price", "colour"]


def parsed(*values: dict[str, Any], errors: tuple[RowError, ...] = ()) -> ParsedFile:
    rows = [RawRow(row_number=i + 2, values={**GOOD, **v}) for i, v in enumerate(values)]
    return ParsedFile(format="csv", rows=rows, errors=list(errors))


def test_repeats_inside_the_file_are_duplicates_and_the_first_row_wins() -> None:
    analysis = analyze(
        parsed(
            {"external_id": "a", "gtin": "4006381333931", "mpn": "M1"},
            {"external_id": "a"},  # same external ID (row 3)
            {"external_id": "b", "gtin": "4006381333931"},  # same GTIN (row 4)
            {"external_id": "c", "mpn": "M1"},  # same brand + MPN (row 5)
            {"external_id": "d", "mpn": "M1", "brand": "Other"},  # other brand: fine
        ),
        VALIDATOR,
    )
    assert [u.external_id for u in analysis.upserts] == ["a", "d"]
    assert [(i.row_number, i.kind, i.field) for i in analysis.issues] == [
        (3, IssueKind.DUPLICATE, "external_id"),
        (4, IssueKind.DUPLICATE, "gtin"),
        (5, IssueKind.DUPLICATE, "mpn"),
    ]
    assert analysis.duplicate_count == 3
    assert analysis.total_rows == 5


def test_structural_errors_and_invalid_rows_are_counted_and_sorted_by_row() -> None:
    analysis = analyze(
        parsed(
            {"name": ""},
            {},
            errors=(RowError(row_number=2 + 5, message="wrong number of columns"),),
        ),
        VALIDATOR,
    )
    assert [(i.row_number, i.field) for i in analysis.issues] == [(2, "name"), (7, None)]
    assert analysis.invalid_count == 2
    assert analysis.total_rows == 3
    assert [u.row_number for u in analysis.upserts] == [3]
