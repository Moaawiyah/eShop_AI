"""Local filesystem adapter (ADR-0018): files live under one configured root.

Defence in depth against traversal: keys must match the strict key grammar, the resolved
path must stay inside the resolved root, symlinked directories are refused, and writes are
atomic (temp file then rename). Files are written 0640, directories 0750.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from app.integrations.errors import InvalidRequest, Unavailable
from app.integrations.storage.keys import (
    content_type_matches,
    is_key,
    validate_folder,
    validate_key,
)
from app.integrations.storage.port import CHUNK_BYTES, ObjectStream, StoredObject


class LocalFileStorage:
    name = "storage_local"

    def __init__(
        self, root: Path, *, max_object_bytes: int = 5 * 1024 * 1024, url_prefix: str = "/media"
    ) -> None:
        self._root = root
        self._max = max_object_bytes
        self._prefix = url_prefix.rstrip("/")

    def _path(self, key: str) -> Path:
        return self._inside(validate_key(key))

    def _inside(self, key: str) -> Path:
        root = self._root.resolve()
        candidate = root / key
        path = candidate.resolve()
        # `resolve()` differs from the plain join when any component is a symlink.
        if not path.is_relative_to(root) or path != candidate:
            raise InvalidRequest("invalid storage key", provider=self.name, operation="resolve")
        return path

    async def put_object(self, key: str, data: bytes, content_type: str) -> StoredObject:
        path = self._path(key)
        if not content_type_matches(key, content_type):
            raise InvalidRequest(
                "content type does not match key", provider=self.name, operation="put_object"
            )
        if not data or len(data) > self._max:
            raise InvalidRequest(
                "object is empty or too large", provider=self.name, operation="put_object"
            )
        try:
            await asyncio.to_thread(self._write, path, data)
        except OSError:
            raise Unavailable(
                "storage write failed", provider=self.name, operation="put_object"
            ) from None
        return StoredObject(key, len(data), content_type, hashlib.sha256(data).hexdigest())

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(handle, "wb") as temp:
                temp.write(data)
            Path(temp_name).chmod(0o640)
            Path(temp_name).replace(path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def get_url(self, key: str) -> str:
        return f"{self._prefix}/{validate_key(key)}"

    async def delete_object(self, key: str) -> bool:
        path = self._path(key)
        try:
            await asyncio.to_thread(path.unlink)
        except FileNotFoundError:
            return False
        except OSError:
            raise Unavailable(
                "storage delete failed", provider=self.name, operation="delete_object"
            ) from None
        return True

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    async def list_keys(self, folder: str) -> list[str]:
        path = self._inside(validate_folder(folder))
        try:
            names = await asyncio.to_thread(os.listdir, path)
        except FileNotFoundError:
            return []
        except OSError:
            raise Unavailable(
                "storage list failed", provider=self.name, operation="list_keys"
            ) from None
        return sorted(key for name in names if is_key(key := f"{folder}/{name}"))

    async def read_object(self, key: str) -> bytes | None:
        path = self._path(key)
        try:
            return await asyncio.to_thread(self._read, path)
        except FileNotFoundError:
            return None
        except OSError:
            raise Unavailable(
                "storage read failed", provider=self.name, operation="read_object"
            ) from None

    def _read(self, path: Path) -> bytes:
        with path.open("rb") as handle:
            data = handle.read(self._max + 1)
        if len(data) > self._max:
            raise OSError("stored object exceeds the size limit")
        return data

    async def open_object(self, key: str) -> ObjectStream | None:
        path = self._path(key)
        try:
            handle = await asyncio.to_thread(path.open, "rb")
            size = await asyncio.to_thread(lambda: os.fstat(handle.fileno()).st_size)
        except FileNotFoundError:
            return None
        except OSError:
            raise Unavailable(
                "storage read failed", provider=self.name, operation="open_object"
            ) from None
        if size > self._max:
            handle.close()
            raise Unavailable("storage read failed", provider=self.name, operation="open_object")

        async def chunks() -> AsyncIterator[bytes]:
            try:
                while block := await asyncio.to_thread(handle.read, CHUNK_BYTES):
                    yield block
            finally:
                handle.close()

        return ObjectStream(size, chunks())
