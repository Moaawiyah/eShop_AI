"""Request-scoped catalog dependencies (SHOP-128)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.modules.catalog.profile import CatalogProfile, catalog_profile


def get_profile(request: Request) -> CatalogProfile:
    """The catalog profile of the process (`CATALOG_PROFILE`), never chosen by a request."""
    return catalog_profile(request.app.state.settings.catalog_profile)


ProfileDep = Annotated[CatalogProfile, Depends(get_profile)]
