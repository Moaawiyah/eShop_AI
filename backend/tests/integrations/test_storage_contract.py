"""Storage adapters against the shared contract, plus local-filesystem safety tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.integrations.errors import InvalidRequest
from app.integrations.storage.keys import make_object_key, validate_key
from app.integrations.storage.local import LocalFileStorage
from app.integrations.storage.memory import MemoryStorage
from tests.integrations.contract import OWNER, PNG, StorageContract

pytestmark = pytest.mark.anyio


class TestMemoryStorage(StorageContract):
    @pytest.fixture
    def adapter(self) -> MemoryStorage:
        return MemoryStorage(max_object_bytes=1024)


class TestLocalFileStorage(StorageContract):
    @pytest.fixture
    def adapter(self, tmp_path: Path) -> LocalFileStorage:
        return LocalFileStorage(tmp_path / "media", max_object_bytes=1024)


async def test_local_files_live_under_the_root_with_restricted_permissions(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "media")
    key = make_object_key("products", OWNER, PNG, "image/png")
    await storage.put_object(key, PNG, "image/png")
    path = tmp_path / "media" / key
    assert path.read_bytes() == PNG
    assert path.stat().st_mode & 0o777 == 0o640
    assert not list((tmp_path / "media").rglob(".tmp-*"))  # no leftover temp files


async def test_symlinked_directory_cannot_escape_the_root(tmp_path: Path) -> None:
    root, outside = tmp_path / "media", tmp_path / "outside"
    (root / "products").mkdir(parents=True)
    outside.mkdir()
    (root / "products" / "evil").symlink_to(outside, target_is_directory=True)
    storage = LocalFileStorage(root)
    key = f"products/evil/{'a' * 64}.png"
    with pytest.raises(InvalidRequest):
        await storage.put_object(key, PNG, "image/png")
    assert list(outside.iterdir()) == []


async def test_failed_write_leaves_no_partial_file(tmp_path: Path) -> None:
    root = tmp_path / "media"
    root.mkdir()
    root.chmod(0o500)
    try:
        if os.access(root, os.W_OK):  # running as root: permissions do not apply
            pytest.skip("directory permissions are not enforced for this user")
        from app.integrations.errors import Unavailable

        with pytest.raises(Unavailable):
            await LocalFileStorage(root).put_object(
                make_object_key("p", "o", PNG, "image/png"), PNG, "image/png"
            )
    finally:
        root.chmod(0o700)


def test_make_object_key_is_content_addressed_and_validated() -> None:
    key = make_object_key("products", OWNER.upper(), PNG, "image/png")
    assert key.startswith(f"products/{OWNER}/")
    assert key.endswith(".png")
    assert validate_key(key) == key
    with pytest.raises(InvalidRequest):
        make_object_key("products", OWNER, PNG, "image/svg+xml")
    with pytest.raises(InvalidRequest):
        make_object_key("products", "../x", PNG, "image/png")
