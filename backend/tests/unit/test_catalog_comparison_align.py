"""Alignment of specification rows for a comparison (no database)."""

from __future__ import annotations

from app.modules.catalog.comparison import MAX_COMPARE, align
from app.modules.catalog.schemas import Specification


def spec(key: str, display: str, unit: str | None = None) -> Specification:
    return Specification(key=key, name=key.title(), value=display, unit=unit, display=display)


def test_rows_are_the_union_in_first_appearance_order_with_nulls() -> None:
    result = align([], [[spec("ram", "8 GB", "GB"), spec("gpu", "A")], [spec("ram", "16 GB")]])
    assert [r.key for r in result.rows] == ["ram", "gpu"]
    assert result.rows[0].unit == "GB"
    assert [c.display if c else None for c in result.rows[1].cells] == ["A", None]


def test_differs_is_true_only_when_displayed_values_differ() -> None:
    result = align([], [[spec("a", "x"), spec("b", "y")], [spec("a", "x"), spec("b", "z")]])
    assert {r.key: r.differs for r in result.rows} == {"a": False, "b": True}


def test_a_missing_cell_counts_as_a_difference() -> None:
    assert align([], [[spec("a", "x")], []]).rows[0].differs is True


def test_the_limit_is_four() -> None:
    assert MAX_COMPARE == 4
