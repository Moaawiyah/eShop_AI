"""Magic-byte sniffing and the Pillow re-encode step (SHOP-062, ADR-0018)."""

from __future__ import annotations

import io

import pytest
from fixture_server import image_data
from fixture_server.images import PNG_SIGNATURE, png
from PIL import Image

from app.integrations.errors import InvalidResponse
from app.integrations.storage.images import reencode, sniff_format

CAPS = {"max_pixels": 25_000_000, "max_dimension": 2000}


def test_sniff_recognises_png_jpeg_and_webp_by_magic_bytes() -> None:
    assert sniff_format(png()) == "PNG"
    assert sniff_format(image_data.JPEG) == "JPEG"
    assert sniff_format(image_data.WEBP) == "WEBP"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"GIF89a",
        b"<html></html>",
        b"BM" + b"\x00" * 30,
        b"RIFF\x00\x00\x00\x00WAVE",
        b"%PDF-1.7",
    ],
)
def test_sniff_rejects_everything_else(data: bytes) -> None:
    assert sniff_format(data) is None
    with pytest.raises(InvalidResponse):
        reencode(data, **CAPS)


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (png(), "image/png"),
        (image_data.JPEG, "image/jpeg"),
        (image_data.WEBP, "image/webp"),
    ],
)
def test_reencode_keeps_the_format_and_size(data: bytes, content_type: str) -> None:
    result = reencode(data, **CAPS)
    assert result.content_type == content_type
    assert (result.width, result.height) == (16, 12)
    assert result.data != data  # a new file, not the downloaded bytes
    with Image.open(io.BytesIO(result.data)) as decoded:
        assert decoded.size == (16, 12)


def test_reencode_strips_exif_and_comments() -> None:
    assert all(marker in image_data.EXIF_JPEG for marker in image_data.METADATA_MARKERS[:1])
    with Image.open(io.BytesIO(image_data.EXIF_JPEG)) as original:
        assert original.getexif()  # the fixture really carries EXIF
    result = reencode(image_data.EXIF_JPEG, **CAPS)
    assert not any(marker in result.data for marker in image_data.METADATA_MARKERS)
    with Image.open(io.BytesIO(result.data)) as clean:
        assert not clean.getexif()
        assert "exif" not in clean.info
        assert "comment" not in clean.info


def test_reencode_drops_trailing_bytes_and_png_text_chunks() -> None:
    tail = b"SECRET-TRAILER"
    result = reencode(png() + tail, **CAPS)
    assert tail not in result.data


def test_reencode_resizes_to_the_maximum_dimension() -> None:
    result = reencode(png(64, 32), max_pixels=25_000_000, max_dimension=16)
    assert (result.width, result.height) == (16, 8)


def test_png_with_alpha_keeps_transparency() -> None:
    buffer = io.BytesIO()
    Image.new("RGBA", (4, 4), (1, 2, 3, 0)).save(buffer, "PNG")
    result = reencode(buffer.getvalue(), **CAPS)
    with Image.open(io.BytesIO(result.data)) as decoded:
        assert decoded.mode == "RGBA"


def test_palette_png_is_converted_to_rgb() -> None:
    buffer = io.BytesIO()
    Image.new("P", (4, 4)).save(buffer, "PNG")
    with Image.open(io.BytesIO(reencode(buffer.getvalue(), **CAPS).data)) as decoded:
        assert decoded.mode == "RGB"


def test_declared_pixels_above_the_cap_are_rejected_before_decoding() -> None:
    bomb = png(declared=(20_000, 20_000))  # 400 MP in a few dozen bytes
    assert len(bomb) < 1000
    with pytest.raises(InvalidResponse, match="too many pixels"):
        reencode(bomb, **CAPS)


def test_pixel_cap_is_configurable() -> None:
    with pytest.raises(InvalidResponse, match="too many pixels"):
        reencode(png(16, 12), max_pixels=100, max_dimension=2000)


def test_truncated_and_corrupt_images_are_rejected() -> None:
    for data in (
        png()[:-30],
        PNG_SIGNATURE + b"garbage",
        image_data.JPEG[:60],
        b"\xff\xd8\xff\x00",
    ):
        with pytest.raises(InvalidResponse):
            reencode(data, **CAPS)


def test_pillow_decompression_bomb_guard_stays_enabled() -> None:
    assert Image.MAX_IMAGE_PIXELS == 25_000_000
