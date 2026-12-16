"""Safe intake of an uploaded import file (NFR-SEC-011): the body is read as a stream and stops
at the size limit; the extension, the declared content type and the content itself must agree
on CSV or JSON. No archive or binary format is accepted; the file name is reduced to a safe
display name (it never becomes a path)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

from app.modules.imports.errors import UnsupportedUploadError, UploadTooLargeError

FileFormat = Literal["csv", "json"]
CONTENT_TYPES: dict[FileFormat, frozenset[str]] = {
    "csv": frozenset({"text/csv", "application/csv", "application/vnd.ms-excel"}),
    "json": frozenset({"application/json", "text/json"}),
}
# Leading bytes of common binary or archive formats: never valid CSV or JSON text.
BINARY_SIGNATURES = (
    b"PK\x03\x04",
    b"%PDF",
    b"MZ",
    b"\x7fELF",
    b"\x1f\x8b",
    b"GIF8",
    b"\x89PNG",
    b"\xff\xd8\xff",
)
UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")
MAX_NAME = 120


@dataclass(frozen=True, slots=True)
class Upload:
    filename: str
    file_format: FileFormat
    content: bytes
    sha256: str


def safe_filename(name: str) -> str:
    """The base name only, reduced to letters, digits, dot, dash, underscore and space."""
    base = re.split(r"[\\/]", name)[-1].strip().strip(".")
    return UNSAFE_NAME.sub("_", base)[-MAX_NAME:] or "upload"


def detect_format(filename: str, content_type: str) -> FileFormat:
    """The format named by BOTH the extension and the content type, else 415."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    declared = content_type.split(";")[0].strip().lower()
    for file_format, types in CONTENT_TYPES.items():
        if extension == file_format and declared in types:
            return file_format
    raise UnsupportedUploadError("Upload a .csv (text/csv) or .json (application/json) file.")


def sniff(file_format: FileFormat, content: bytes) -> None:
    """Reject content that does not look like text of the declared format."""
    head = content[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not head or head.startswith(BINARY_SIGNATURES) or b"\x00" in content[:4096]:
        raise UnsupportedUploadError("The file content is not CSV or JSON text.")
    if file_format == "json" and head[:1] not in (b"{", b"["):
        raise UnsupportedUploadError("The file content is not JSON.")
    if file_format == "csv" and head[:1] in (b"{", b"["):
        raise UnsupportedUploadError("The file content looks like JSON, not CSV.")


async def read_limited(
    chunks: AsyncIterator[bytes], limit: int, declared_length: int | None = None
) -> bytes:
    """The whole body, refusing as soon as it exceeds `limit` bytes (413)."""
    if declared_length is not None and declared_length > limit:
        raise UploadTooLargeError(limit)
    received = bytearray()
    async for chunk in chunks:
        received.extend(chunk)
        if len(received) > limit:
            raise UploadTooLargeError(limit)
    return bytes(received)


def build_upload(filename: str, content_type: str, content: bytes) -> Upload:
    name = safe_filename(filename)
    file_format = detect_format(name, content_type)
    sniff(file_format, content)
    return Upload(name, file_format, content, hashlib.sha256(content).hexdigest())
