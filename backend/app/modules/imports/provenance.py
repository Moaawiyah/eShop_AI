"""Source columns of verified products (SHOP-128, FR-IMP-026/027).

`source_name`, `source_url` and `verified_on` say where the product was verified;
`spec_source.<key>` is the page behind one specification value; `image_source_url` is the page
that states a photograph's author and licence. All are optional for ordinary files. The
`realworld` profile requires them, so a value without a source is a row error, never stored.
URLs are recorded and shown as links; the server never fetches them.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from urllib.parse import urlsplit

from app.modules.catalog.import_models import ProductSource
from app.modules.imports.fields import Cell, CellError, clean_text

SOURCE_COLUMNS = frozenset({"source_name", "source_url", "verified_on", "image_source_url"})
SPEC_SOURCE_PREFIX = "spec_source."
URL_LIMIT = 1000


def https_url(values: Mapping[str, Cell], field: str) -> str | None:
    """A plain public https link, or None when the cell is empty."""
    url = clean_text(values, field, limit=URL_LIMIT)
    if url is None:
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise CellError(f"{field} must be an https URL") from None
    if (
        parts.scheme != "https"
        or "." not in (parts.hostname or "")
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or any(c.isspace() or c in "\\<>\"'" for c in url)
    ):
        raise CellError(f"{field} must be an https URL")
    return url


def product_source(values: Mapping[str, Cell], *, required: bool) -> ProductSource | None:
    name = clean_text(values, "source_name", limit=120)
    url = https_url(values, "source_url")
    verified = clean_text(values, "verified_on", limit=10)
    if name is None and url is None and verified is None and not required:
        return None
    if name is None or url is None or verified is None:
        raise CellError("source_name, source_url and verified_on are required together")
    try:
        return ProductSource(name, url, date.fromisoformat(verified))
    except ValueError:
        raise CellError("verified_on must be a date (YYYY-MM-DD)") from None


def specification_sources(
    values: Mapping[str, Cell], keys: Collection[str], *, required: bool
) -> dict[str, str]:
    """The source page of each given specification; an orphan source is an error."""
    found = {
        column.removeprefix(SPEC_SOURCE_PREFIX): url
        for column in values
        if column.startswith(SPEC_SOURCE_PREFIX) and (url := https_url(values, column)) is not None
    }
    if orphans := sorted(set(found) - set(keys)):
        raise CellError(f"{SPEC_SOURCE_PREFIX}{orphans[0]} has no specification value")
    if required and (missing := sorted(set(keys) - set(found))):
        raise CellError(f"specification {missing[0]} has no recorded source")
    return found
