"""Catalog profiles never share a store and the wrong pair stops start-up (FR-IMP-025, AC-057)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app import seed
from app.core.settings import Settings
from app.modules.catalog.demo_data import load_demo_categories, load_demo_dataset
from app.modules.catalog.profile import catalog_profile
from app.modules.catalog.realworld_taxonomy import load_extra_attributes, realworld_categories

REALWORLD: dict[str, Any] = {
    "catalog_profile": "realworld",
    "postgres_db": "eshop_realworld",
    "redis_db": 1,
    "storage_adapter": "local",
    "storage_local_root": "/var/media-realworld",
}


def build(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)


def test_the_default_profile_is_synthetic_with_every_earlier_rule() -> None:
    profile = catalog_profile(build().catalog_profile)
    assert profile.name == "synthetic"
    assert (profile.ratings_enabled, profile.active_needs_image) == (True, True)
    assert not profile.sources_required


def test_a_matching_realworld_configuration_starts() -> None:
    profile = catalog_profile(build(**REALWORLD).catalog_profile)
    assert (profile.ratings_enabled, profile.active_needs_image) == (False, False)
    assert profile.sources_required


@pytest.mark.parametrize(
    ("change", "names"),
    [
        ({"postgres_db": "eshop"}, "POSTGRES_DB"),
        ({"redis_db": 0}, "REDIS_DB"),
        ({"redis_db": 2}, "REDIS_DB"),
        ({"storage_local_root": "/var/realworld/../media"}, "STORAGE_LOCAL_ROOT"),
        ({"storage_local_root": "/var/media"}, "STORAGE_LOCAL_ROOT"),
    ],
)
def test_realworld_refuses_a_store_of_the_synthetic_profile(
    change: dict[str, Any], names: str
) -> None:
    with pytest.raises(ValidationError, match=names):
        build(**{**REALWORLD, **change})


@pytest.mark.parametrize(
    "stores",
    [
        {"postgres_db": "eshop_realworld"},
        {"redis_db": 1},
        {"storage_adapter": "local", "storage_local_root": "/var/media-realworld"},
    ],
)
def test_synthetic_refuses_a_store_of_the_realworld_profile(stores: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="CATALOG_PROFILE=synthetic"):
        build(**stores)


def test_realworld_is_refused_in_a_shared_environment() -> None:
    with pytest.raises(ValidationError, match="local only"):
        build(app_env="staging", allowed_origins=["https://shop.example"], **REALWORLD)


def test_an_unknown_profile_is_refused() -> None:
    with pytest.raises(ValidationError):
        build(catalog_profile="mixed")


def test_each_seed_command_refuses_the_other_profile() -> None:
    assert "synthetic" in str(seed.refusal_reason(build(), "realworld"))
    assert "realworld" in str(seed.refusal_reason(build(**REALWORLD), "demo"))
    assert seed.refusal_reason(build(**REALWORLD), "realworld") is None
    assert seed.refusal_reason(build(), "demo") is None


def test_the_realworld_taxonomy_extends_the_shared_one_without_changing_it() -> None:
    shared, extended = load_demo_categories(), realworld_categories()
    assert [c.path for c in shared] == [c.path for c in extended]
    extras = load_extra_attributes()
    for before, after in zip(shared, extended, strict=True):
        assert after.attributes == before.attributes + extras.get(before.slug, ())
    assert load_demo_dataset().categories == shared  # the synthetic dataset is untouched
