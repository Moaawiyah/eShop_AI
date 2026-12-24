"""Deterministic identifiers for imported products (SHOP-055).

A product without an explicit SKU gets one derived from its source and external ID, so a
re-import finds the same product and never invents a second SKU for it.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal

from app.modules.catalog.demo_data import brand_slug
from app.modules.catalog.domain import SpecValue

__all__ = ["brand_slug", "comparable", "derive_sku", "derive_slug", "gtin14", "gtin_forms"]

SKU_LIMIT = 40
SLUG_LIMIT = 80


def _words(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")


def gtin14(value: str) -> str:
    """The GTIN padded to 14 digits: the same item code whatever length a source uses."""
    return value.zfill(14)


def gtin_forms(value: str) -> list[str]:
    """Every length (GTIN-8, UPC-A, EAN-13, GTIN-14) this code can be stored as."""
    full = gtin14(value)
    return [full[14 - n :] for n in (8, 12, 13, 14) if not full[: 14 - n].strip("0")]


def derive_sku(source: str, external_id: str) -> str:
    """`<SOURCE>-<EXTERNAL-ID>`, shortened with a hash suffix when it exceeds 40 characters."""
    base = "-".join(part for part in (_words(source), _words(external_id)) if part) or "IMPORT"
    if len(base) <= SKU_LIMIT:
        return base
    digest = hashlib.sha256(f"{source}\x00{external_id}".encode()).hexdigest()[:10].upper()
    return f"{base[: SKU_LIMIT - 11].rstrip('-')}-{digest}"


def derive_slug(name: str, sku: str) -> str:
    """Kebab-case name followed by the unique SKU, at most 80 characters."""
    tail = sku.lower()
    head = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[: SLUG_LIMIT - len(tail) - 1]
    return f"{head.strip('-')}-{tail}" if head.strip("-") else tail


def comparable(value: SpecValue) -> SpecValue:
    """A canonical form for equality checks (`16`, `16.0` and `16.000` are the same number)."""
    if isinstance(value, bool) or not isinstance(value, Decimal):
        return value
    return value.quantize(Decimal("0.001")).normalize()
