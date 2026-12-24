"""Search words of verified products (SHOP-128): from the category and sourced values only."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.shopper_words import corrected, shopper_words
from app.modules.catalog.type_words import TYPE_WORDS, type_words

QUIET = AttributeRow(1, 1, "noise_cancelling", "Noise cancelling", "boolean", None, True, True, 0)


def text(name: str, *path: str, **specs: object) -> str:
    return " ".join(type_words(name, path, [QUIET], specs)).lower()  # type: ignore[arg-type]


def test_type_words_come_from_the_category_but_not_the_department() -> None:
    found = text("Vexel One", "smartphones-tablets", "tablets").split()
    assert found == ["tablet"]
    assert "headphones" in text("Vexel Bud", "audio", "headphones", "earbuds")


def test_only_a_sourced_yes_adds_the_attribute() -> None:
    assert "noise cancelling" in text("V", "headphones", noise_cancelling=True)
    assert "noise" not in text("V", "headphones", noise_cancelling=False)
    assert "noise" not in text("V", "headphones")


def test_resolution_and_wifi_names() -> None:
    assert "4k" in text("V", "monitors", resolution="3840 x 2160").split()
    assert "4k" not in text("V", "monitors", resolution="1920 x 1080").split()
    for spelling in ("Router WiFi 7", "Router Wi-Fi 7"):
        assert "wifi wi-fi 7" in text(spelling, "routers")
    assert "wifi wi-fi 6e" in text("V", "routers", wifi_standard="Wi-Fi 6E")


def test_a_measured_screen_is_found_by_its_nominal_size() -> None:
    assert {"54in", "55in"} <= set(text("V", "tvs", screen_size_in=Decimal("54.6")).split())
    assert "65in" in text("V", "tvs", screen_size_in=Decimal("64.5")).split()
    assert text("V", "tvs", screen_size_in=Decimal("27")).split().count("27in") == 1


def test_a_refresh_rate_is_found_as_shoppers_write_it() -> None:
    assert "144hz" in text("V", "monitors", refresh_rate_hz=Decimal("144")).split()


def test_a_console_ranks_above_its_accessories() -> None:
    assert text("Arc PlayStation 5", "gaming", "consoles").split().count("playstation") == 6
    assert "playstation" not in text("Arc PlayStation 5 pad", "gaming", "controllers").split()


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("55 inch tv", ["55in", "tv"]),
        ('27" monitor', ["27in", "monitor"]),
        ("15.6-inch laptop", ["15in", "laptop"]),
        ("WiFi7 router", ["wifi7", "router"]),
        ("wi-fi 6e router", ["wifi6e", "router"]),
        ("powerbank", ["power", "bank"]),
        ("mice", ["mouse"]),
        ("strider 7 in black", ["strider", "7", "in", "black"]),
        ("55 in tv", ["55in", "tv"]),
    ],
)
def test_searches_are_turned_into_catalog_words(typed: str, expected: list[str]) -> None:
    assert shopper_words(typed).split() == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("labtop", "laptop"),
        ("tabelt", "tablet"),
        ("speeker", "speaker"),
        ("mointor", "monitor"),
        ("printer", "printer"),
        ("vexel strider", "vexel strider"),
    ],
)
def test_only_mistyped_product_types_are_corrected(typed: str, expected: str) -> None:
    assert corrected(typed) == expected


def test_every_type_word_belongs_to_a_known_category() -> None:
    assert set(TYPE_WORDS) <= {c.slug for c in load_demo_dataset().categories}
