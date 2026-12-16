"""Product-data adapters against the shared contract (mock and CSV/JSON file adapter)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.integrations.errors import InvalidResponse, NotFound
from app.integrations.product_data.csv_json import CsvJsonProductData
from app.integrations.product_data.mock import MockProductData
from app.integrations.product_data.models import ProductRecord
from tests.fixtures import FIXTURE_DIR
from tests.integrations.contract import ProductDataContract

pytestmark = pytest.mark.anyio


class TestMockProductData(ProductDataContract):
    @pytest.fixture
    def adapter(self) -> MockProductData:
        return MockProductData()


class TestCsvFileProductData(ProductDataContract):
    @pytest.fixture
    def adapter(self) -> CsvJsonProductData:
        return CsvJsonProductData(FIXTURE_DIR / "product_data" / "products.csv")


class TestJsonFileProductData(ProductDataContract):
    @pytest.fixture
    def adapter(self) -> CsvJsonProductData:
        return CsvJsonProductData(FIXTURE_DIR / "product_data" / "products.json")


async def test_file_adapter_converts_fixture_rows_to_typed_records() -> None:
    products = await CsvJsonProductData(
        FIXTURE_DIR / "product_data" / "products.csv"
    ).fetch_products()
    assert products[0] == ProductRecord(
        external_id="fx-1", name="Fixture Laptop 15", brand="Fixbrand", category="Laptops",
        price_cents=129900, description="Synthetic laptop", sku="FXL-15",
        gtin="4006381333931", mpn="FL-15",
    )  # fmt: skip
    assert products[2].gtin is None  # empty CSV cells become absent values


async def test_file_adapter_reports_invalid_rows_by_number() -> None:
    adapter = CsvJsonProductData(FIXTURE_DIR / "product_data" / "products_bad.csv")
    with pytest.raises(InvalidResponse, match="rows 3, 4"):
        await adapter.fetch_products()


async def test_file_adapter_without_or_with_missing_file_raises_not_found(tmp_path: Path) -> None:
    with pytest.raises(NotFound):
        await CsvJsonProductData(None).fetch_products()
    with pytest.raises(NotFound):
        await CsvJsonProductData(tmp_path / "missing.csv").fetch_prices()


async def test_mock_accepts_injected_records() -> None:
    record = ProductRecord(external_id="a", name="A", brand="B", category="C", price_cents=5)
    assert list(await MockProductData([record]).fetch_products()) == [record]
