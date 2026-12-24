"""In-memory storage mock: the default adapter for tests and local development."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator

from app.integrations.errors import InvalidRequest
from app.integrations.storage.keys import content_type_matches, validate_folder, validate_key
from app.integrations.storage.port import CHUNK_BYTES, ObjectStream, StoredObject


class MemoryStorage:
    name = "storage_memory"

    def __init__(
        self, *, max_object_bytes: int = 5 * 1024 * 1024, url_prefix: str = "/media"
    ) -> None:
        self._max = max_object_bytes
        self._prefix = url_prefix.rstrip("/")
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def put_object(self, key: str, data: bytes, content_type: str) -> StoredObject:
        validate_key(key)
        if not content_type_matches(key, content_type):
            raise InvalidRequest(
                "content type does not match key", provider=self.name, operation="put_object"
            )
        if not data or len(data) > self._max:
            raise InvalidRequest(
                "object is empty or too large", provider=self.name, operation="put_object"
            )
        self.objects[key] = (data, content_type)
        return StoredObject(key, len(data), content_type, hashlib.sha256(data).hexdigest())

    def get_url(self, key: str) -> str:
        return f"{self._prefix}/{validate_key(key)}"

    async def delete_object(self, key: str) -> bool:
        return self.objects.pop(validate_key(key), None) is not None

    async def exists(self, key: str) -> bool:
        return validate_key(key) in self.objects

    async def list_keys(self, folder: str) -> list[str]:
        prefix = f"{validate_folder(folder)}/"
        return sorted(k for k in self.objects if k.rpartition("/")[0] + "/" == prefix)

    async def read_object(self, key: str) -> bytes | None:
        stored = self.objects.get(validate_key(key))
        return stored[0] if stored else None

    async def open_object(self, key: str) -> ObjectStream | None:
        stored = self.objects.get(validate_key(key))
        if stored is None:
            return None
        data = stored[0]

        async def chunks() -> AsyncIterator[bytes]:
            for start in range(0, len(data), CHUNK_BYTES):
                yield data[start : start + CHUNK_BYTES]

        return ObjectStream(len(data), chunks())
