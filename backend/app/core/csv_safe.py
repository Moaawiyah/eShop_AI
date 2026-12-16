"""CSV export hygiene against spreadsheet formula injection (NFR-SEC-012, SECURITY section 4).

A cell that a spreadsheet would treat as a formula (it starts with `=`, `+`, `-`, `@`, a tab or
a carriage return, possibly after leading whitespace) is prefixed with an apostrophe so it is
shown as text. Every CSV the application produces must go through `csv_cell` / `write_csv`.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value: object) -> str:
    """The text of one cell, neutralized when it could start a formula."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)  # a number cannot carry a formula
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip(" ").startswith(FORMULA_PREFIXES) else text


def write_csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    """A CSV document (CRLF line ends, minimal quoting) with every cell neutralized."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([csv_cell(h) for h in header])
    for row in rows:
        writer.writerow([csv_cell(cell) for cell in row])
    return buffer.getvalue()
