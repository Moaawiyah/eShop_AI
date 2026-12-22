"""Row validation (FR-IMP-004, AC-021, AC-023): one raw row becomes a `ProductUpsert` or a list of
field problems. Pure of the database; the category directory and the allowed image hosts are
passed in. Every problem of a row is reported, not only the first.

Columns are documented in `docs/import-format.md`; unknown columns are ignored and reported once.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection

from app.integrations.product_data.models import RawRow
from app.modules.catalog import CatalogValidationError, ImportCategory, ImportDirectory
from app.modules.catalog.domain import SpecValue, validate_price_cents, validate_sku
from app.modules.catalog.import_models import ImportImage, ProductUpsert
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.imports.fields import Cell, CellError, clean_text, identifier, price_cents
from app.modules.imports.gtin import is_valid_gtin
from app.modules.imports.issues import IssueKind, RowIssue
from app.modules.imports.provenance import (
    SOURCE_COLUMNS,
    SPEC_SOURCE_PREFIX,
    https_url,
    product_source,
    specification_sources,
)

KNOWN_COLUMNS = frozenset(
    {"external_id", "name", "brand", "category", "price_cents", "description", "sku", "gtin"}
    | {"mpn", "status", "image_url", "image_license", "image_attribution", "image_alt"}
    | SOURCE_COLUMNS
)
SPEC_PREFIX = "spec."
STATUSES = ("draft", "active")
SOURCE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,39}")
RESERVED_SOURCES = frozenset({"admin", "demo", "perf"})  # never overwritten by an import


def valid_source(source: str) -> bool:
    return bool(SOURCE_PATTERN.fullmatch(source)) and source not in RESERVED_SOURCES


def unknown_columns(columns: Collection[str]) -> list[str]:
    prefixes = (SPEC_PREFIX, SPEC_SOURCE_PREFIX)
    return sorted(c for c in columns if c not in KNOWN_COLUMNS and not c.startswith(prefixes))


class _Problems:
    def __init__(self, row_number: int) -> None:
        self.row_number = row_number
        self.issues: list[RowIssue] = []

    def add(self, field: str, reason: str) -> None:
        self.issues.append(RowIssue(self.row_number, IssueKind.INVALID, field, reason))

    def read[T](self, field: str, reader: Callable[[], T]) -> T | None:
        try:
            return reader()
        except (CellError, CatalogValidationError) as error:
            self.add(field, str(error))
            return None

    def require[T](self, field: str, value: T | None) -> T | None:
        if value is None and not any(i.field == field for i in self.issues):
            self.add(field, f"{field} is required")
        return value


class RowValidator:
    def __init__(
        self,
        source: str,
        directory: ImportDirectory,
        image_hosts: Collection[str],
        profile: CatalogProfile = SYNTHETIC_PROFILE,
    ) -> None:
        self._source = source
        self._directory = directory
        self._hosts = image_hosts
        self._profile = profile

    def validate(self, row: RawRow) -> ProductUpsert | list[RowIssue]:
        v: dict[str, Cell] = dict(row.values)
        p = _Problems(row.row_number)
        external_id = p.require(
            "external_id", p.read("external_id", lambda: identifier(v, "external_id", limit=100))
        )
        name = p.require("name", p.read("name", lambda: clean_text(v, "name", limit=300)))
        brand = p.require("brand", p.read("brand", lambda: clean_text(v, "brand", limit=100)))
        reference = p.require(
            "category", p.read("category", lambda: clean_text(v, "category", limit=100))
        )
        cents = p.read("price_cents", lambda: validate_price_cents(price_cents(v)))
        description = p.read(
            "description", lambda: clean_text(v, "description", limit=5000, multiline=True)
        )
        mpn = p.read("mpn", lambda: identifier(v, "mpn", limit=100))
        sku = p.read("sku", lambda: _sku(identifier(v, "sku", limit=40)))
        gtin = p.read("gtin", lambda: _gtin(identifier(v, "gtin", limit=14)))
        status = p.read("status", lambda: _status(clean_text(v, "status", limit=10)))
        image = p.read("image_url", lambda: self._image(v, name or ""))
        category = self._directory.category(reference) if reference else None
        if reference is not None and category is None:
            p.add("category", "category does not exist or is archived")
        active = status == "active"
        if active and image is None and self._profile.active_needs_image:
            p.add("image_url", "an active product needs an image")
        specs = self._specs(v, category, p, active=active)
        required = self._profile.sources_required
        provenance = p.read("source_url", lambda: product_source(v, required=required))
        sources = p.read("spec_source", lambda: specification_sources(v, specs, required=required))
        if p.issues or external_id is None or name is None or brand is None:
            return p.issues
        if category is None or cents is None:
            return p.issues
        return ProductUpsert(
            row_number=row.row_number,
            source=self._source,
            external_id=external_id,
            name=name,
            description=description,
            brand=brand,
            category_slug=category.slug,
            price_cents=cents,
            sku=sku,
            gtin=gtin,
            mpn=mpn,
            status=status or "draft",
            specifications=specs,
            image=image,
            provenance=provenance,
            specification_sources=sources or {},
        )

    def _image(self, v: dict[str, Cell], name: str) -> ImportImage | None:
        url = clean_text(v, "image_url", limit=500)
        if url is None:
            return None
        licence = clean_text(v, "image_license", limit=200)
        attribution = clean_text(v, "image_attribution", limit=300)
        if licence is None or attribution is None:
            raise CellError("image_url needs image_license and image_attribution")
        page = https_url(v, "image_source_url")
        if page is None and self._profile.sources_required:
            raise CellError("image_url needs image_source_url")
        self._directory.check_image(url, self._hosts)
        alt = clean_text(v, "image_alt", limit=200) or name[:200] or "Product image"
        return ImportImage(url, licence, attribution, alt, page)

    @staticmethod
    def _specs(
        v: dict[str, Cell],
        category: ImportCategory | None,
        p: _Problems,
        *,
        active: bool,
    ) -> dict[str, SpecValue]:
        if category is None:
            return {}
        given = {
            key.removeprefix(SPEC_PREFIX): value
            for key, value in v.items()
            if key.startswith(SPEC_PREFIX) and value not in ("", None)
        }
        checked = p.read(
            "specifications", lambda: category.check_specifications(given, require_required=active)
        )
        return dict(checked or {})


def _sku(value: str | None) -> str | None:
    return None if value is None else validate_sku(value)


def _gtin(value: str | None) -> str | None:
    if value is not None and not is_valid_gtin(value):
        raise CellError("gtin check digit or length is invalid")
    return value


def _status(value: str | None) -> str | None:
    if value is not None and value.lower() not in STATUSES:
        raise CellError("status must be draft or active")
    return None if value is None else value.lower()
