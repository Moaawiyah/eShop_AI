"""What each catalog profile allows (SHOP-128, ADR-0029, FR-IMP-025 to 029).

The rules live here once; listings, the import and the back office ask the profile instead of
comparing names. `synthetic` keeps every rule the catalog had before the profiles existed.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.settings_catalog import CatalogProfileName


@dataclass(frozen=True, slots=True)
class CatalogProfile:
    name: CatalogProfileName
    ratings_enabled: bool  # reviews and ratings are stored, shown, filtered and sorted on
    active_needs_image: bool  # the M5 rule; `realworld` shows a labelled placeholder instead
    sources_required: bool  # facts need a recorded source, so only the import may write them


SYNTHETIC_PROFILE = CatalogProfile("synthetic", True, True, False)
REALWORLD_PROFILE = CatalogProfile("realworld", False, False, True)
_PROFILES = {p.name: p for p in (SYNTHETIC_PROFILE, REALWORLD_PROFILE)}


def catalog_profile(name: CatalogProfileName) -> CatalogProfile:
    return _PROFILES[name]
