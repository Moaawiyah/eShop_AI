"""The `product_data` port (ADR-0017). Consumers depend on this protocol only."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from app.integrations.product_data.models import ParsedFile, PriceRecord, ProductRecord


class ProductDataSource(Protocol):
    name: str

    async def fetch_products(self) -> Sequence[ProductRecord]:
        """Return all products the source offers. Raises `IntegrationError` on failure."""
        ...

    async def fetch_prices(self) -> Sequence[PriceRecord]:
        """Return current prices keyed by `external_id`."""
        ...

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        """Parse an uploaded CSV or JSON file into generic rows with row numbers.

        Raises `InvalidResponse` for unsupported types, oversize or malformed files.
        """
        ...
