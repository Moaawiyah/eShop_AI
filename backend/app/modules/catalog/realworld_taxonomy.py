"""Taxonomy of the `realworld` profile (SHOP-128, ADR-0029 rule 2).

The departments, categories and attribute schemas are those of the synthetic dataset
(`demo/categories.json`, unchanged). `realworld/attributes.json` adds the few attributes that
verified sources state and the synthetic schema lacks. None is ever `required`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.modules.catalog.demo_data import load_demo_categories
from app.modules.catalog.demo_models import AttributeDef, FlatCategory
from app.modules.catalog.domain import CatalogValidationError

EXTRA_ATTRIBUTES = Path(__file__).parent / "realworld" / "attributes.json"
_Extras = TypeAdapter(dict[str, tuple[AttributeDef, ...]])


def load_extra_attributes(path: Path = EXTRA_ATTRIBUTES) -> Mapping[str, tuple[AttributeDef, ...]]:
    try:
        return _Extras.validate_python(json.loads(path.read_text("utf-8")))
    except ValidationError as error:
        raise CatalogValidationError("invalid realworld attributes") from error


def realworld_categories() -> tuple[FlatCategory, ...]:
    """The shared categories with the extra attributes appended; keys stay unique per path."""
    extras = dict(load_extra_attributes())
    categories = tuple(
        replace(category, attributes=category.attributes + extras.pop(category.slug, ()))
        for category in load_demo_categories()
    )
    if extras:
        raise CatalogValidationError(f"unknown category {sorted(extras)[0]}")
    own = {category.slug: category.attributes for category in categories}
    for category in categories:
        keys = [a.key for slug in category.path for a in own[slug]]
        if len(set(keys)) != len(keys):
            raise CatalogValidationError(f"duplicate attribute key under {category.slug}")
    return categories
