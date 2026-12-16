"""Safe, generic CSV and JSON parsing (NFR-SEC-011): stdlib only, bounded in size,
rows, columns, field length and nesting depth. No business validation here."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from app.integrations.errors import InvalidResponse
from app.integrations.product_data.models import JsonScalar, ParsedFile, RawRow, RowError

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 50
MAX_FIELD_CHARS = 10_000
MAX_JSON_DEPTH = 4
PROVIDER = "product_data"


def _fail(message: str) -> InvalidResponse:
    return InvalidResponse(message, provider=PROVIDER, operation="parse_file")


def _decode(content: bytes, max_bytes: int) -> str:
    if len(content) > max_bytes:
        raise _fail("file exceeds the size limit")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _fail("file is not valid UTF-8") from None
    if "\x00" in text:
        raise _fail("file contains NUL bytes")
    return text


def parse_csv(content: bytes, max_bytes: int = MAX_BYTES) -> ParsedFile:
    text = _decode(content, max_bytes)
    reader = csv.reader(io.StringIO(text), strict=True)
    try:
        header = next(reader, None)
        if not header or any(not name.strip() for name in header):
            raise _fail("CSV needs a header row with named columns")
        header = [name.strip() for name in header]
        if len(header) > MAX_COLUMNS or len(set(header)) != len(header):
            raise _fail("CSV header has too many or duplicate columns")
        rows: list[RawRow] = []
        errors: list[RowError] = []
        for index, record in enumerate(reader, start=2):
            if index - 1 > MAX_ROWS:
                raise _fail("file has too many rows")
            if not any(cell.strip() for cell in record):
                continue
            if len(record) != len(header):
                errors.append(RowError(row_number=index, message="wrong number of columns"))
            elif any(len(cell) > MAX_FIELD_CHARS for cell in record):
                errors.append(RowError(row_number=index, message="field is too long"))
            else:
                rows.append(RawRow(row_number=index, values=dict(zip(header, record, strict=True))))
    except csv.Error:
        raise _fail("CSV is malformed") from None
    return ParsedFile(format="csv", rows=rows, errors=errors)


def _depth(value: Any, level: int = 0) -> int:
    if level > MAX_JSON_DEPTH:
        return level
    if isinstance(value, dict):
        return max((_depth(v, level + 1) for v in value.values()), default=level + 1)
    if isinstance(value, list):
        return max((_depth(v, level + 1) for v in value), default=level + 1)
    return level


def _scalar_or_list(value: Any) -> bool:
    scalar = (str, int, float, bool, type(None))
    return isinstance(value, scalar) or (
        isinstance(value, list) and all(isinstance(v, scalar) for v in value)
    )


def parse_json(content: bytes, max_bytes: int = MAX_BYTES) -> ParsedFile:
    text = _decode(content, max_bytes)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):  # includes JSONDecodeError and oversized integers
        raise _fail("JSON is malformed") from None
    if isinstance(data, dict) and isinstance(data.get("products"), list):
        data = data["products"]
    if not isinstance(data, list):
        raise _fail("JSON must be an array of records or an object with a 'products' array")
    if len(data) > MAX_ROWS:
        raise _fail("file has too many rows")
    if _depth(data) > MAX_JSON_DEPTH:
        raise _fail("JSON is nested too deeply")
    rows: list[RawRow] = []
    errors: list[RowError] = []
    for index, item in enumerate(data, start=1):
        if not isinstance(item, dict) or len(item) > MAX_COLUMNS:
            errors.append(RowError(row_number=index, message="record must be a flat object"))
        elif not all(_scalar_or_list(v) for v in item.values()):
            errors.append(RowError(row_number=index, message="nested values are not supported"))
        elif any(isinstance(v, str) and len(v) > MAX_FIELD_CHARS for v in item.values()):
            errors.append(RowError(row_number=index, message="field is too long"))
        else:
            values: dict[str, JsonScalar | list[JsonScalar]] = dict(item)
            rows.append(RawRow(row_number=index, values=values))
    return ParsedFile(format="json", rows=rows, errors=errors)


def parse_file(filename: str, content: bytes, max_bytes: int = MAX_BYTES) -> ParsedFile:
    """Dispatch on the file extension (case-insensitive); anything else is rejected."""
    lowered = filename.lower()
    if lowered.endswith(".csv"):
        return parse_csv(content, max_bytes)
    if lowered.endswith(".json"):
        return parse_json(content, max_bytes)
    raise _fail("only .csv and .json files are supported")
