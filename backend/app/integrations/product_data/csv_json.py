"""File-backed adapter: reads one local CSV or JSON file (ADR-0017, no network)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.integrations.errors import InvalidResponse, NotFound
from app.integrations.product_data import parsing
from app.integrations.product_data.models import ParsedFile, PriceRecord, ProductRecord

PROVIDER = "product_data_file"


class CsvJsonProductData:
    name = PROVIDER

    def __init__(self, path: Path | None, *, max_bytes: int = parsing.MAX_BYTES) -> None:
        self._path = path
        self._max_bytes = max_bytes

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        return parsing.parse_file(filename, content, self._max_bytes)

    async def _load(self, operation: str) -> ParsedFile:
        if self._path is None:
            raise NotFound(
                "no product data file configured", provider=PROVIDER, operation=operation
            )
        path = self._path
        try:
            content = await asyncio.to_thread(path.read_bytes)
        except OSError:
            raise NotFound(
                "product data file unreadable", provider=PROVIDER, operation=operation
            ) from None
        return self.parse_file(path.name, content)

    async def fetch_products(self) -> Sequence[ProductRecord]:
        parsed = await self._load("fetch_products")
        return _convert(parsed, ProductRecord, "fetch_products")

    async def fetch_prices(self) -> Sequence[PriceRecord]:
        parsed = await self._load("fetch_prices")
        # A price feed may be the full product file: only the price columns are read.
        return _convert(parsed, PriceRecord, "fetch_prices", fields=set(PriceRecord.model_fields))


def _convert[T: BaseModel](
    parsed: ParsedFile, model: type[T], operation: str, fields: set[str] | None = None
) -> list[T]:
    """Validate every row; any failure raises with the offending row numbers (no silent skips)."""
    records: list[T] = []
    bad = [error.row_number for error in parsed.errors]
    for row in parsed.rows:
        values = {
            k: v
            for k, v in row.values.items()
            if v not in ("", None) and (fields is None or k in fields)
        }
        try:
            records.append(model.model_validate(values))
        except ValidationError:
            bad.append(row.row_number)
    if bad:
        rows = ", ".join(str(n) for n in sorted(bad)[:10])
        raise InvalidResponse(
            f"invalid records at rows {rows}", provider=PROVIDER, operation=operation
        )
    return records
