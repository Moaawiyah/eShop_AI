"""Price sync product-status scope (SHOP-059): active by default, validated at start-up."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from app.core.settings_price_sync import SYNCABLE_STATUSES
from app.modules.catalog import SYNCABLE_STATUSES as CATALOG_STATUSES
from app.modules.catalog import CatalogPriceSync

MakeSettings = Callable[..., Settings]


def test_only_active_products_are_synced_by_default(make_settings: MakeSettings) -> None:
    assert make_settings().price_sync_status_list == ["active"]


def test_draft_can_be_listed_explicitly_and_the_list_is_normalised(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings(price_sync_product_statuses=" Draft, active,draft ")
    assert settings.price_sync_status_list == ["draft", "active"]


@pytest.mark.parametrize("value", ["archived", "active,archived", "deleted", "", " , "])
def test_invalid_or_empty_statuses_are_rejected_at_start_up(
    make_settings: MakeSettings, value: str
) -> None:
    with pytest.raises(ValidationError):
        make_settings(price_sync_product_statuses=value)


def test_the_settings_and_the_catalog_agree_on_the_syncable_statuses() -> None:
    assert SYNCABLE_STATUSES == CATALOG_STATUSES == ("draft", "active")


@pytest.mark.parametrize("statuses", [["archived"], ["active", "archived"], []])
def test_the_catalog_refuses_to_reprice_archived_or_nothing(statuses: list[str]) -> None:
    with pytest.raises(ValueError, match="subset"):
        CatalogPriceSync(None, statuses)  # type: ignore[arg-type]
