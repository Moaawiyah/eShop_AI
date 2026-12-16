"""Image scenarios for the safe-ingestion tests (SHOP-062): `/img/<scenario>`.

Scenarios: `png`, `jpeg`, `webp`, `exif-jpeg` (metadata markers to strip), `wrong-magic`
(HTML bytes served as `image/png`), `oversized` (declared and real size above 5 MB),
`oversized-stream` (no Content-Length, endless-looking chunks: the client must abort),
`bomb` (a tiny PNG whose header declares 20000 x 20000 pixels), `redirect-metadata`
(302 to the cloud metadata address), `redirect-ok` (302 to `/img/png`), `slow`, `not-found`.
All synthetic; standard library only.
"""

from __future__ import annotations

import struct
import zlib

from fixture_server import image_data

OVERSIZED_BYTES = 5 * 1024 * 1024 + 4096
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(width: int = 16, height: int = 12, *, declared: tuple[int, int] | None = None) -> bytes:
    """A valid RGB gradient PNG; `declared` lies about the size in IHDR (decompression bomb)."""
    rows = b"".join(
        b"\x00" + b"".join(bytes((x * 15 % 256, y * 20 % 256, 128)) for x in range(width))
        for y in range(height)
    )
    w, h = declared or (width, height)
    header = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )


def body_for(scenario: str) -> tuple[bytes, str] | None:
    """(body, content type) for the static scenarios, None for unknown or special ones."""
    table: dict[str, tuple[bytes, str]] = {
        "png": (png(), "image/png"),
        "jpeg": (image_data.JPEG, "image/jpeg"),
        "webp": (image_data.WEBP, "image/webp"),
        "exif-jpeg": (image_data.EXIF_JPEG, "image/jpeg"),
        "wrong-magic": (b"<html><body>not an image</body></html>", "image/png"),
        "bomb": (png(declared=(20000, 20000)), "image/png"),
        "oversized": (PNG_SIGNATURE + b"\x00" * OVERSIZED_BYTES, "image/png"),
    }
    return table.get(scenario)
