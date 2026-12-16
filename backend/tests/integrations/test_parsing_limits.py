"""Safe parsing limits for uploaded CSV/JSON (NFR-SEC-011)."""

from __future__ import annotations

import json

import pytest

from app.integrations.errors import InvalidResponse
from app.integrations.product_data import parsing


def test_size_limit() -> None:
    with pytest.raises(InvalidResponse, match="size limit"):
        parsing.parse_csv(b"a,b\n1,2\n", max_bytes=3)


def test_csv_bom_blank_lines_and_row_numbers() -> None:
    parsed = parsing.parse_csv("﻿a,b\n1,2\n\n3,4\n".encode())
    assert [(r.row_number, r.values) for r in parsed.rows] == [
        (2, {"a": "1", "b": "2"}),
        (4, {"a": "3", "b": "4"}),
    ]


@pytest.mark.parametrize(
    "content", [b"a,a\n1,2\n", b",b\n1,2\n", b"a,b\n\x00,2\n", b'a\n"unterminated\n']
)
def test_csv_structural_rejections(content: bytes) -> None:
    with pytest.raises(InvalidResponse):
        parsing.parse_csv(content)


def test_csv_too_many_columns_rows_and_long_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(InvalidResponse):
        parsing.parse_csv((",".join(f"c{i}" for i in range(60)) + "\n").encode())
    monkeypatch.setattr(parsing, "MAX_ROWS", 2)
    with pytest.raises(InvalidResponse, match="too many rows"):
        parsing.parse_csv(b"a\n1\n2\n3\n")
    long_row = parsing.parse_csv(f"a\n{'x' * (parsing.MAX_FIELD_CHARS + 1)}\n".encode())
    assert long_row.errors[0].message == "field is too long"


def test_csv_formula_cells_are_kept_as_plain_text() -> None:
    parsed = parsing.parse_csv(b'a\n=HYPERLINK("http://x")\n')
    assert (
        parsed.rows[0].values["a"] == '=HYPERLINK("http://x")'
    )  # neutralised on export, never evaluated


def test_json_accepts_array_or_products_object() -> None:
    assert len(parsing.parse_json(b'[{"a": 1}, {"a": 2}]').rows) == 2
    assert len(parsing.parse_json(b'{"products": [{"a": 1}]}').rows) == 1


def test_json_row_errors_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    parsed = parsing.parse_json(
        json.dumps([1, {"a": {"b": 1}}, {"a": "x" * 10_001}, {"a": [1, "z"]}]).encode()
    )
    assert [e.row_number for e in parsed.errors] == [1, 2, 3]
    assert [r.row_number for r in parsed.rows] == [4]
    with pytest.raises(InvalidResponse, match="nested too deeply"):
        parsing.parse_json(b'[{"a": [[[[[1]]]]]}]')
    with pytest.raises(InvalidResponse, match="malformed"):
        parsing.parse_json(b"[" * 100_000)
    monkeypatch.setattr(parsing, "MAX_ROWS", 1)
    with pytest.raises(InvalidResponse, match="too many rows"):
        parsing.parse_json(b"[{},{}]")
