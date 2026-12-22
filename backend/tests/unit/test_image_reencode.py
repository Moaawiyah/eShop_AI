"""Magic-byte sniffing and the Pillow re-encode step (SHOP-062, ADR-0018)."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from fixture_server import image_data
from fixture_server.images import PNG_SIGNATURE, png
from PIL import Image

import app
from app.integrations.errors import InvalidResponse
from app.integrations.storage.images import reencode, sniff_format

CAPS = {"max_pixels": 25_000_000, "max_dimension": 2000}
SIGNATURES = {
    "JPEG": b"\xff\xd8\xff\xe0",
    "PNG": PNG_SIGNATURE,
    "WEBP": b"RIFF\x00\x00\x00\x00WEBP",
}


def _encoded(image_format: str, mode: str = "RGB") -> bytes:
    """A real image in a format the ingestion does not support."""
    buffer = io.BytesIO()
    Image.new(mode, (4, 4)).save(buffer, image_format)
    return buffer.getvalue()


def _signed_tiff() -> bytes:
    """The CVE-2026-137940 carrier: a mode-`I` (signed 32-bit) TIFF holding INT32_MIN."""
    image = Image.new("I", (4, 4))
    image.putpixel((0, 0), -(2**31))
    buffer = io.BytesIO()
    image.save(buffer, "TIFF")
    return buffer.getvalue()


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


@pytest.mark.parametrize("image_format", ["TIFF", "GIF", "BMP", "ICO", "PPM", "TGA", "JPEG2000"])
def test_real_images_in_unsupported_formats_are_rejected(image_format: str) -> None:
    with pytest.raises(InvalidResponse, match="unsupported image type"):
        reencode(_encoded(image_format), **CAPS)


def test_signed_tiff_is_a_real_mode_i_image_and_is_rejected() -> None:
    data = _signed_tiff()
    with Image.open(io.BytesIO(data)) as decoded:  # Pillow itself would open it
        assert (decoded.format, decoded.mode) == ("TIFF", "I")
    with pytest.raises(InvalidResponse, match="unsupported image type"):
        reencode(data, **CAPS)


@pytest.mark.parametrize("disguise", sorted(SIGNATURES))
@pytest.mark.parametrize("forgery", ["prepended", "overwritten"])
def test_tiff_disguised_by_a_supported_signature_is_rejected(
    disguise: str, forgery: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A forged signature passes the sniffer, but only the decoder it names may run."""
    signature, tiff = SIGNATURES[disguise], _signed_tiff()
    forged = signature + (tiff if forgery == "prepended" else tiff[len(signature) :])
    assert sniff_format(forged) == disguise
    offered: list[list[str]] = []
    original = Image.open

    def spy(source: io.BytesIO, *, formats: list[str]) -> Image.Image:
        offered.append(formats)
        return original(source, formats=formats)

    monkeypatch.setattr(Image, "open", spy)
    with pytest.raises(InvalidResponse, match="could not be decoded"):
        reencode(forged, **CAPS)
    assert offered == [[disguise]]  # never TIFF


def test_sixteen_bit_png_is_only_converted_to_rgb() -> None:
    """A supported file can still decode to an integer mode; it leaves as plain RGB."""
    buffer = io.BytesIO()
    Image.new("I;16", (4, 4), 65_535).save(buffer, "PNG")
    with Image.open(io.BytesIO(buffer.getvalue())) as decoded:
        assert decoded.mode.startswith("I")
    with Image.open(io.BytesIO(reencode(buffer.getvalue(), **CAPS).data)) as clean:
        assert (clean.format, clean.mode) == ("PNG", "RGB")


def test_multi_picture_jpeg_is_reduced_to_one_plain_jpeg() -> None:
    """Pillow opens an MPO through its JPEG decoder; only the first frame is kept."""
    buffer = io.BytesIO()
    frame = Image.new("RGB", (4, 4), (200, 10, 10))
    frame.save(buffer, "MPO", save_all=True, append_images=[Image.new("RGB", (4, 4))])
    with Image.open(io.BytesIO(buffer.getvalue())) as decoded:
        assert (decoded.format, getattr(decoded, "n_frames", 1)) == ("MPO", 2)
    with Image.open(io.BytesIO(reencode(buffer.getvalue(), **CAPS).data)) as clean:
        assert (clean.format, getattr(clean, "n_frames", 1)) == ("JPEG", 1)


BACKEND = Path(app.__file__).parents[1]


def _python_files_matching(pattern: str, *folders: str) -> list[str]:
    return sorted(
        str(path.relative_to(BACKEND))
        for folder in folders
        for path in (BACKEND / folder).rglob("*.py")
        if re.search(pattern, path.read_text("utf-8"))
    )


def test_no_code_uses_pillow_image_math() -> None:
    """CVE-2026-137940 needs ImageMath: the exception in `security/exceptions.toml` is only
    justified while nothing uses it."""
    folders = ("app", "scripts", "perf", "migrations")
    assert _python_files_matching(r"ImageMath|_imagingmath", *folders) == []


def test_pillow_is_used_only_by_the_reencode_module() -> None:
    """Every image goes through `reencode`, which pins the decoder to the sniffed format."""
    users = _python_files_matching(r"(?m)^\s*(from|import) PIL\b", "app", "scripts", "perf")
    assert users == ["app/integrations/storage/images.py"]


@pytest.mark.parametrize("data", [png(), image_data.JPEG, image_data.WEBP])
def test_webp_output_is_a_clean_webp_whatever_the_input(data: bytes) -> None:
    result = reencode(data, **CAPS, output_format="webp")
    assert result.content_type == "image/webp"
    assert sniff_format(result.data) == "WEBP"
    assert (result.width, result.height) == (16, 12)


def test_webp_output_keeps_transparency_strips_metadata_and_one_frame() -> None:
    buffer = io.BytesIO()
    Image.new("RGBA", (4, 4), (1, 2, 3, 0)).save(buffer, "PNG")
    clear = reencode(buffer.getvalue(), **CAPS, output_format="webp").data
    with Image.open(io.BytesIO(clear)) as decoded:
        assert decoded.mode == "RGBA"
    result = reencode(image_data.EXIF_JPEG, **CAPS, output_format="webp")
    assert not any(marker in result.data for marker in image_data.METADATA_MARKERS)
    frames = io.BytesIO()
    other = Image.new("RGB", (4, 4), (200, 0, 0))
    Image.new("RGB", (4, 4)).save(frames, "WEBP", save_all=True, append_images=[other])
    single = reencode(frames.getvalue(), **CAPS, output_format="webp").data
    with Image.open(io.BytesIO(single)) as decoded:
        assert getattr(decoded, "n_frames", 1) == 1


@pytest.mark.parametrize("disguise", sorted(SIGNATURES))
def test_webp_output_does_not_widen_what_is_decoded(disguise: str) -> None:
    with pytest.raises(InvalidResponse):
        reencode(SIGNATURES[disguise] + _signed_tiff(), **CAPS, output_format="webp")
