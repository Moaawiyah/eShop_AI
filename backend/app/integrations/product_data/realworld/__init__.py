"""Verified real products (SHOP-128, ADR-0029): manifest, checks and conversion to an import file.

The manifest is local, git-ignored third-party material; this package holds the code only.
"""

from app.integrations.product_data.realworld.convert import import_document
from app.integrations.product_data.realworld.manifest import (
    Manifest,
    ManifestError,
    VerifiedProduct,
    load_manifest,
)
from app.integrations.product_data.realworld.simulation import (
    simulated_price_cents,
    simulated_stock,
)

__all__ = [
    "Manifest",
    "ManifestError",
    "VerifiedProduct",
    "import_document",
    "load_manifest",
    "simulated_price_cents",
    "simulated_stock",
]
