"""Helpers for the image-ingestion tests: an ingestor over a mock transport."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx2
from fixture_server.images import png

from app.integrations.http.client import HttpLimits
from app.integrations.storage.ingest import ImageIngestor
from app.integrations.storage.memory import MemoryStorage
from tests.integrations.support import HOST, Harness, RecordingPolicy, make_harness

IMAGE_URL = f"https://{HOST}/img/a.png"
MAX_BYTES = 4096


def image_response(body: bytes, content_type: str = "image/png") -> httpx2.Response:
    return httpx2.Response(200, content=body, headers={"content-type": content_type})


def make_ingestor(
    handler: Callable[[httpx2.Request], Any],
    *,
    policy: RecordingPolicy | None = None,
    resolver: Callable[..., Any] | None = None,
    max_bytes: int = MAX_BYTES,
    max_pixels: int = 1_000_000,
) -> tuple[ImageIngestor, Harness, MemoryStorage]:
    harness = make_harness(
        handler,
        policy=policy,
        resolver=resolver,
        limits=HttpLimits(max_response_bytes=max_bytes),
    )
    storage = MemoryStorage()
    ingestor = ImageIngestor(
        harness.client,
        storage,
        max_bytes=max_bytes,
        max_pixels=max_pixels,
        max_dimension=64,
    )
    return ingestor, harness, storage


def serve_png(request: httpx2.Request) -> httpx2.Response:
    return image_response(png())
