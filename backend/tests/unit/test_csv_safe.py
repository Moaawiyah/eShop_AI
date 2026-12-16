"""CSV formula-injection neutralization (NFR-SEC-012)."""

from __future__ import annotations

import csv
import io

import pytest

from app.core.csv_safe import csv_cell, write_csv


@pytest.mark.parametrize(
    "value", ["=1+1", "+SUM(A1)", "-2+3", "@cmd", "\tTAB", "\rCR", "  =padded", '=HYPERLINK("x")']
)
def test_formula_prefixes_are_neutralized(value: str) -> None:
    assert csv_cell(value) == "'" + value


@pytest.mark.parametrize("value", ["plain", "a=b", "x-y", "", "1,5", " leading space"])
def test_ordinary_text_is_unchanged(value: str) -> None:
    assert csv_cell(value) == value


def test_numbers_none_and_booleans_are_plain_text() -> None:
    assert [csv_cell(v) for v in (12, -3, 4.5, None, True)] == ["12", "-3", "4.5", "", "True"]


def test_write_csv_neutralizes_headers_and_cells_and_round_trips() -> None:
    document = write_csv(["=h", "b"], [["=cmd|' /C calc'!A0", 7], ["ok", "line\nbreak"]])
    rows = list(csv.reader(io.StringIO(document)))
    assert rows[0] == ["'=h", "b"]
    assert rows[1] == ["'=cmd|' /C calc'!A0", "7"]
    assert rows[2] == ["ok", "line\nbreak"]
