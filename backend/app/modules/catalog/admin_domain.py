"""Pure back-office catalog rules (SHOP-042): status transitions, image references and
specification validation. Reuses `domain.py`; no database or framework imports."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Collection, Mapping
from urllib.parse import urlsplit

from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.domain import (
    AttributeType,
    CatalogValidationError,
    ProductStatus,
    SpecValue,
    validate_spec_value,
)

# draft -> active -> archived; an archived product can be restored to draft or active.
# Same-status requests are no-ops (no write, no audit entry); nothing else is allowed.
TRANSITIONS: Mapping[ProductStatus, frozenset[ProductStatus]] = {
    ProductStatus.DRAFT: frozenset({ProductStatus.ACTIVE}),
    ProductStatus.ACTIVE: frozenset({ProductStatus.ARCHIVED}),
    ProductStatus.ARCHIVED: frozenset({ProductStatus.DRAFT, ProductStatus.ACTIVE}),
}
# Site-relative assets live under the storefront's public `demo/` directory.
# Segments start with an alphanumeric, so `.` and `..` can never appear.
SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
LOCAL_IMAGE = re.compile(rf"/demo/(?:{SEGMENT}/)*{SEGMENT}\.(?:svg|png|jpg|jpeg|webp|avif)")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOST_PATTERN = re.compile(rf"{LABEL}(?:\.{LABEL})+")
MAX_LOCAL_LENGTH = 200
MAX_URL_LENGTH = 500


def can_transition(current: ProductStatus, target: ProductStatus) -> bool:
    return target in TRANSITIONS[current]


def validate_image_reference(url: str, allowed_hosts: Collection[str]) -> str:
    """Return the storage key for an image reference; the server never fetches it.

    Accepts a `/demo/...` asset path, or an `https` URL whose exact host is allow-listed.
    Rejects traversal, credentials, ports other than 443, IP literals and control characters.
    """
    if LOCAL_IMAGE.fullmatch(url) and len(url) <= MAX_LOCAL_LENGTH:
        return url.lstrip("/")
    if not url.isascii() or not url.isprintable() or url != url.strip() or " " in url:
        raise CatalogValidationError("image URL contains invalid characters")
    if len(url) > MAX_URL_LENGTH or "\\" in url:
        raise CatalogValidationError("image URL is malformed")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise CatalogValidationError("image URL is malformed") from None
    host = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or parts.fragment
        or not HOST_PATTERN.fullmatch(host)
        or _is_ip(host)
    ):
        raise CatalogValidationError("image must be a /demo/ asset path or an allowed https URL")
    if host not in allowed_hosts:
        raise CatalogValidationError("image host is not allowed")
    return url


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def validate_specifications(
    values: Mapping[str, object], schema: list[AttributeRow], *, require_all_required: bool
) -> dict[str, SpecValue]:
    """Check values against the category's effective attributes (own and inherited).

    Rejects unknown keys, wrong types and out-of-range values. With `require_all_required`
    (activation, and every edit of an active product) required attributes must be present.
    """
    by_key = {a.key: a for a in schema}
    unknown = sorted(set(values) - set(by_key))
    if unknown:
        raise CatalogValidationError(f"unknown specification attribute: {unknown[0]}")
    checked: dict[str, SpecValue] = {}
    for key, value in values.items():
        try:
            checked[key] = validate_spec_value(AttributeType(by_key[key].data_type), value)
        except CatalogValidationError:
            raise CatalogValidationError(
                f"specification {key} must be of type {by_key[key].data_type}"
            ) from None
    if require_all_required:
        missing = sorted(a.key for a in schema if a.required and a.key not in checked)
        if missing:
            raise CatalogValidationError(f"missing required specification: {missing[0]}")
    return checked
