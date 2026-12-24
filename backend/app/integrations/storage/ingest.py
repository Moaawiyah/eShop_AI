"""Remote image ingestion (ADR-0018, FR-IMP image rules, NFR-SEC-017). Worker-only.

`ImageIngestor.ingest` downloads one allow-listed URL through the shared `HttpClient`
(exact-host allow-list, https only, public addresses, connect to the validated IP, at most
3 re-validated redirects, Gatekeeper check, streamed size cap), checks the magic bytes,
re-encodes the pixels with Pillow under the pixel cap and stores the NEW bytes under a
server-generated, content-hash key. Original bytes are discarded. Nothing here runs unless
the composition root built an ingestor (feature flag on).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.integrations.errors import InvalidResponse
from app.integrations.http.client import HttpClient
from app.integrations.storage.images import PROVIDER, OutputFormat, reencode, sniff_format
from app.integrations.storage.keys import make_object_key
from app.integrations.storage.port import ObjectStorage, StoredObject

OPERATION = "fetch"


@dataclass(frozen=True, slots=True)
class IngestedImage:
    stored: StoredObject
    width: int
    height: int


class ImageIngestor:
    def __init__(
        self,
        http: HttpClient,
        storage: ObjectStorage,
        *,
        max_bytes: int,
        max_pixels: int,
        max_dimension: int,
        namespace: str = "products",
        output_format: OutputFormat = "source",
    ) -> None:
        self._http = http
        self._storage = storage
        self._max_bytes = max_bytes
        self._max_pixels = max_pixels
        self._max_dimension = max_dimension
        self._namespace = namespace
        self._output_format: OutputFormat = output_format

    async def aclose(self) -> None:
        await self._http.aclose()

    async def ingest(self, url: str, owner_id: str) -> IngestedImage:
        """Fetch, validate, re-encode and store one image. Raises an `IntegrationError`."""
        response = await self._http.request(
            PROVIDER, OPERATION, "GET", url, headers={"Accept": "image/png,image/jpeg,image/webp"}
        )
        body = response.body
        if len(body) > self._max_bytes:
            raise InvalidResponse("image exceeds the size cap", provider=PROVIDER, operation="size")
        if sniff_format(body) is None:
            raise InvalidResponse("unsupported image type", provider=PROVIDER, operation="sniff")
        image = await asyncio.to_thread(
            reencode,
            body,
            max_pixels=self._max_pixels,
            max_dimension=self._max_dimension,
            output_format=self._output_format,
        )
        key = make_object_key(self._namespace, owner_id, image.data, image.content_type)
        stored = await self._storage.put_object(key, image.data, image.content_type)
        return IngestedImage(stored, image.width, image.height)
