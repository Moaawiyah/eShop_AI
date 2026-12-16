"""Server-generated object keys and their validation (ADR-0018, path traversal defence)."""

from __future__ import annotations

import hashlib
import re

from app.integrations.errors import InvalidRequest

CONTENT_TYPE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_SEGMENT = r"[a-z0-9][a-z0-9_-]{0,63}"
_FILENAME = r"[a-z0-9][a-z0-9_-]{0,127}\.(?:jpg|png|webp)"
_KEY = re.compile(rf"(?:{_SEGMENT}/){{1,3}}{_FILENAME}")
MAX_KEY_LENGTH = 255


def make_object_key(namespace: str, owner_id: str, data: bytes, content_type: str) -> str:
    """`<namespace>/<owner_id>/<sha256>.<ext>`, e.g. `products/<product_id>/<sha256>.png`."""
    extension = CONTENT_TYPE_EXTENSIONS.get(content_type)
    if extension is None:
        raise InvalidRequest("unsupported content type", provider="storage", operation="make_key")
    key = f"{namespace}/{owner_id.lower()}/{hashlib.sha256(data).hexdigest()}.{extension}"
    return validate_key(key)


def validate_key(key: str) -> str:
    """Accept only lowercase `a/b/<name>.<ext>` keys; no dots segments, slashes, backslashes."""
    if len(key) > MAX_KEY_LENGTH or _KEY.fullmatch(key) is None:
        raise InvalidRequest("invalid storage key", provider="storage", operation="validate_key")
    return key


def content_type_matches(key: str, content_type: str) -> bool:
    return CONTENT_TYPE_EXTENSIONS.get(content_type) == key.rsplit(".", 1)[-1]
