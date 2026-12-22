"""Shared adapter contract suites (ADR-0003, AC-049).

Every adapter of a port is registered in the matching `test_*_contract.py` module by
subclassing the suite and providing an `adapter` fixture; the same assertions then run
against the mock and the real adapters. Suites are plain classes (no `Test` prefix) so
pytest only collects the concrete subclasses.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from app.integrations.errors import InvalidRequest, InvalidResponse
from app.integrations.product_data.port import ProductDataSource
from app.integrations.storage.keys import make_object_key
from app.integrations.storage.port import ObjectStorage
from tests.fixtures import fixture_bytes

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic image bytes"
OWNER = "0b1c2d3e-0000-4000-8000-000000000001"


class ProductDataContract:
    """Behaviour every `ProductDataSource` must show. Subclasses provide `adapter`."""

    pytestmark = pytest.mark.anyio

    @pytest.fixture
    def adapter(self) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    async def test_fetch_products_returns_typed_unique_records(
        self, adapter: ProductDataSource
    ) -> None:
        products = await adapter.fetch_products()
        assert products
        assert len({p.external_id for p in products}) == len(products)
        assert all(isinstance(p.price_cents, int) and p.price_cents >= 0 for p in products)

    async def test_fetch_prices_cover_the_products(self, adapter: ProductDataSource) -> None:
        products = {p.external_id: p.price_cents for p in await adapter.fetch_products()}
        prices = {p.external_id: p.price_cents for p in await adapter.fetch_prices()}
        assert prices == products

    async def test_fetch_is_deterministic(self, adapter: ProductDataSource) -> None:
        assert await adapter.fetch_products() == await adapter.fetch_products()

    @pytest.mark.parametrize("name", ["products.csv", "products.json", "PRODUCTS.CSV"])
    def test_parse_file_keeps_row_numbers(self, adapter: ProductDataSource, name: str) -> None:
        kind = name.rsplit(".", 1)[1].lower()
        parsed = adapter.parse_file(name, fixture_bytes("product_data", f"products.{kind}"))
        assert parsed.format == kind
        assert [r.row_number for r in parsed.rows] == ([2, 3, 4] if kind == "csv" else [1, 2, 3])
        assert parsed.rows[1].values["name"] == "Fixture Phone, Pro"
        assert parsed.errors == []

    def test_parse_file_reports_structural_row_errors(self, adapter: ProductDataSource) -> None:
        parsed = adapter.parse_file("bad.csv", fixture_bytes("product_data", "products_bad.csv"))
        assert [r.row_number for r in parsed.rows] == [2, 3]
        assert [e.row_number for e in parsed.errors] == [4]

    @pytest.mark.parametrize(
        ("name", "content"),
        [
            ("notes.txt", b"hello"),
            ("data.json", b"{not json"),
            ("data.json", b'{"a": 1}'),
            ("data.csv", b"\xff\xfe\x00bad"),
            ("data.csv", b""),
        ],
    )
    def test_parse_file_rejects_unusable_input(
        self, adapter: ProductDataSource, name: str, content: bytes
    ) -> None:
        with pytest.raises(InvalidResponse):
            adapter.parse_file(name, content)


class StorageContract:
    """Behaviour every `ObjectStorage` must show. Subclasses provide `adapter`."""

    pytestmark = pytest.mark.anyio

    @pytest.fixture
    def adapter(self) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    async def test_put_get_url_exists_delete_roundtrip(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        stored = await adapter.put_object(key, PNG, "image/png")
        assert (stored.key, stored.size) == (key, len(PNG))
        assert stored.sha256 == hashlib.sha256(PNG).hexdigest()
        assert await adapter.exists(key)
        assert adapter.get_url(key).endswith(key)
        assert await adapter.delete_object(key) is True
        assert not await adapter.exists(key)
        assert await adapter.delete_object(key) is False

    async def test_read_object_returns_stored_bytes_or_none(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        assert await adapter.read_object(key) is None
        await adapter.put_object(key, PNG, "image/png")
        assert await adapter.read_object(key) == PNG

    async def test_open_object_streams_the_stored_bytes_or_none(
        self, adapter: ObjectStorage
    ) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        assert await adapter.open_object(key) is None
        await adapter.put_object(key, PNG, "image/png")
        stream = await adapter.open_object(key)
        assert stream is not None
        assert stream.size == len(PNG)
        assert b"".join([chunk async for chunk in stream.chunks]) == PNG

    async def test_list_keys_names_the_objects_of_one_folder(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        other = make_object_key("products", f"{OWNER}0", PNG, "image/png")
        for name in (key, other):
            await adapter.put_object(name, PNG, "image/png")
        assert await adapter.list_keys(key.rpartition("/")[0]) == [key]
        assert await adapter.list_keys("products/none") == []
        for bad in ("", "../x", "products/..", "/products", "products//1", "products/1/"):
            with pytest.raises(InvalidRequest):
                await adapter.list_keys(bad)

    async def test_put_is_idempotent(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        assert await adapter.put_object(key, PNG, "image/png") == await adapter.put_object(
            key, PNG, "image/png"
        )

    @pytest.mark.parametrize(
        "key",
        [
            "../etc/passwd.png",
            "products/../../x.png",
            "/etc/passwd.png",
            "products//x.png",
            "products\\x.png",
            "products/%2e%2e/x.png",
            "products/x/./y.png",
            "products/x/y.PNG",
            "products/x/y.svg",
            "products/x/y.png/",
            "products/x/y\x00.png",
            "products/x/.hidden.png",
            "",
            "a/" * 5 + "y.png",
            "p/" + "x" * 300 + ".png",
        ],
    )
    async def test_bad_keys_are_rejected(self, adapter: ObjectStorage, key: str) -> None:
        with pytest.raises(InvalidRequest):
            await adapter.put_object(key, PNG, "image/png")
        with pytest.raises(InvalidRequest):
            adapter.get_url(key)
        with pytest.raises(InvalidRequest):
            await adapter.delete_object(key)
        with pytest.raises(InvalidRequest):
            await adapter.read_object(key)

    async def test_content_type_must_match_the_key_extension(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, PNG, "image/png")
        with pytest.raises(InvalidRequest):
            await adapter.put_object(key, PNG, "image/jpeg")

    async def test_empty_and_oversize_objects_are_rejected(self, adapter: ObjectStorage) -> None:
        key = make_object_key("products", OWNER, b"x", "image/png")
        with pytest.raises(InvalidRequest):
            await adapter.put_object(key, b"", "image/png")
        with pytest.raises(InvalidRequest):
            await adapter.put_object(key, b"x" * 2048, "image/png")
