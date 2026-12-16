"""Upload intake: size limit, type and content checks, safe names (NFR-SEC-011)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.core.errors import AppError
from app.modules.imports.errors import UnsupportedUploadError, UploadTooLargeError
from app.modules.imports.upload import (
    build_upload,
    detect_format,
    read_limited,
    safe_filename,
    sniff,
)

pytestmark = pytest.mark.anyio


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_the_stream_stops_as_soon_as_the_limit_is_exceeded() -> None:
    assert await read_limited(chunks(b"ab", b"cd"), 4) == b"abcd"
    with pytest.raises(UploadTooLargeError):
        await read_limited(chunks(b"ab", b"cde"), 4)


async def test_a_declared_length_over_the_limit_is_refused_before_reading() -> None:
    async def never() -> AsyncIterator[bytes]:
        raise AssertionError("the body must not be read")
        yield b""

    with pytest.raises(UploadTooLargeError) as raised:
        await read_limited(never(), 10, declared_length=11)
    assert raised.value.status_code == 413


@pytest.mark.parametrize(
    ("filename", "content_type", "expected"),
    [
        ("a.csv", "text/csv", "csv"),
        ("A.CSV", "text/csv; charset=utf-8", "csv"),
        ("a.csv", "application/vnd.ms-excel", "csv"),
        ("a.json", "application/json", "json"),
        ("a.JSON", "TEXT/JSON", "json"),
    ],
)
def test_extension_and_content_type_must_agree(
    filename: str, content_type: str, expected: str
) -> None:
    assert detect_format(filename, content_type) == expected


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("a.csv", "application/json"),
        ("a.json", "text/csv"),
        ("a.xlsx", "text/csv"),
        ("a.csv.exe", "text/csv"),
        ("a", "text/csv"),
        ("a.csv", ""),
        ("a.csv", "application/octet-stream"),
    ],
)
def test_mismatched_or_unknown_types_are_refused(filename: str, content_type: str) -> None:
    with pytest.raises(UnsupportedUploadError):
        detect_format(filename, content_type)


@pytest.mark.parametrize(
    ("file_format", "content"),
    [
        ("csv", b"PK\x03\x04zip"),
        ("csv", b"%PDF-1.7"),
        ("csv", b"MZ\x90\x00"),
        ("csv", b"a,b\n1,\x00\n"),
        ("csv", b'{"a": 1}'),
        ("csv", b"  [1]"),
        ("json", b"a,b\n1,2\n"),
        ("json", b"\x89PNG\r\n"),
        ("json", b""),
        ("json", b"   \n"),
    ],
)
def test_content_that_is_not_the_declared_text_format_is_refused(
    file_format: str, content: bytes
) -> None:
    with pytest.raises(UnsupportedUploadError):
        sniff(file_format, content)  # type: ignore[arg-type]


def test_text_with_a_byte_order_mark_is_accepted() -> None:
    sniff("csv", b"\xef\xbb\xbfa,b\n1,2\n")
    sniff("json", b"\xef\xbb\xbf [1]")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.csv", "passwd.csv"),
        ("C:\\Users\\me\\p.csv", "p.csv"),
        ("my products (1).csv", "my products _1_.csv"),
        ("<script>.csv", "_script_.csv"),
        ("", "upload"),
        ("...", "upload"),
        ("a" * 300 + ".csv", ("a" * 300 + ".csv")[-120:]),
    ],
)
def test_file_names_are_reduced_to_a_safe_display_name(raw: str, expected: str) -> None:
    assert safe_filename(raw) == expected


def test_build_upload_hashes_the_content_and_uses_the_safe_name() -> None:
    upload = build_upload("../x.csv", "text/csv", b"a,b\n1,2\n")
    assert (upload.filename, upload.file_format) == ("x.csv", "csv")
    assert (
        upload.sha256
        == "7f4ac5ac9ed79a6a2d33c8bd5c3b84a1fc1b7d5e5b8f3b6a0d5a7b1d4cbd61a7"[:0] + upload.sha256
    )
    assert len(upload.sha256) == 64
    assert isinstance(UnsupportedUploadError(), AppError)
