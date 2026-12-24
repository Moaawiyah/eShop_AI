"""Safe image decoding and re-encoding (ADR-0018, NFR-SEC-017, SECURITY T-09).

The downloaded bytes are never stored or served. Order of checks: magic bytes (never the
`Content-Type` header) -> declared pixel count from the header, before any decoding ->
full decode (Pillow's own decompression-bomb limit stays on) -> a NEW image is built from the
pixels only and written out, so EXIF, ICC profiles, comments and any trailing data are gone.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageFile, UnidentifiedImageError

from app.integrations.errors import InvalidResponse

PROVIDER = "image_ingest"
DEFAULT_MAX_PIXELS = 25_000_000
Image.MAX_IMAGE_PIXELS = DEFAULT_MAX_PIXELS  # Pillow warns above this and raises at twice it
ImageFile.LOAD_TRUNCATED_IMAGES = False  # a truncated file is rejected, not half-decoded
OutputFormat = Literal["source", "webp"]
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


@dataclass(frozen=True, slots=True)
class ReencodedImage:
    data: bytes
    content_type: str
    width: int
    height: int


def sniff_format(data: bytes) -> str | None:
    """`PNG`, `JPEG` or `WEBP` from the leading magic bytes, else None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def reencode(
    data: bytes, *, max_pixels: int, max_dimension: int, output_format: OutputFormat = "source"
) -> ReencodedImage:
    """Decode under the pixel cap and return clean re-encoded bytes, in the detected format or as
    WebP. Raises `InvalidResponse`."""
    detected = sniff_format(data)
    if detected is None:
        raise _reject("unsupported image type")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=[detected]) as source:
                width, height = source.size
                if width < 1 or height < 1 or width * height > max_pixels:
                    raise _reject("image has too many pixels")
                source.load()
                clean = _clean_copy(source)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _reject("image has too many pixels") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise _reject("image could not be decoded") from None
    clean.thumbnail((max_dimension, max_dimension))
    return _encode(clean, "WEBP" if output_format == "webp" else detected)


def _clean_copy(source: Image.Image) -> Image.Image:
    """A fresh image holding only pixel data (first frame; no `info`, EXIF or profiles)."""
    mode = "RGBA" if source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info else "RGB"
    converted = source.convert(mode)
    return Image.frombytes(mode, converted.size, converted.tobytes())


def _encode(image: Image.Image, detected: str) -> ReencodedImage:
    buffer = io.BytesIO()
    if detected == "JPEG" and image.mode == "RGBA":
        detected = "PNG"  # a JPEG cannot carry alpha
    if detected == "JPEG":
        image.save(buffer, "JPEG", quality=85, optimize=True)
    elif detected == "WEBP":
        image.save(buffer, "WEBP", quality=85)
    else:
        image.save(buffer, "PNG", optimize=True)
    return ReencodedImage(buffer.getvalue(), FORMATS[detected], *image.size)


def _reject(message: str) -> InvalidResponse:
    return InvalidResponse(message, provider=PROVIDER, operation="reencode")
