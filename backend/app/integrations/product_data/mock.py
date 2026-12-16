"""Deterministic mock adapter, the default source for development and tests.

Serves a fixed in-memory dataset (synthetic data only) or records injected by a test, e.g.
loaded from a recorded fixture. No files, no network, no randomness.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.integrations.product_data import parsing
from app.integrations.product_data.models import ParsedFile, PriceRecord, ProductRecord

DEFAULT_PRODUCTS: tuple[ProductRecord, ...] = (
    ProductRecord(
        external_id="mock-1001",
        name="Mock Laptop 14",
        brand="Mockbrand",
        category="Laptops",
        price_cents=89_900,
        gtin="4006381333931",
        mpn="ML-14",
    ),
    ProductRecord(
        external_id="mock-1002",
        name="Mock Phone X",
        brand="Mockbrand",
        category="Phones",
        price_cents=49_900,
        mpn="MP-X",
    ),
    ProductRecord(
        external_id="mock-1003",
        name="Mock Earbuds",
        brand="Soundmock",
        category="Audio",
        price_cents=7_900,
    ),
)


class MockProductData:
    name = "product_data_mock"

    def __init__(
        self,
        products: Sequence[ProductRecord] = DEFAULT_PRODUCTS,
        prices: Sequence[PriceRecord] | None = None,
    ) -> None:
        self._products = tuple(products)
        self._prices = (
            tuple(prices)
            if prices is not None
            else tuple(
                PriceRecord(external_id=p.external_id, price_cents=p.price_cents) for p in products
            )
        )

    async def fetch_products(self) -> Sequence[ProductRecord]:
        return list(self._products)

    async def fetch_prices(self) -> Sequence[PriceRecord]:
        return list(self._prices)

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        return parsing.parse_file(filename, content)
