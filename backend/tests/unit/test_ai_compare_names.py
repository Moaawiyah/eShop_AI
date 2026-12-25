"""Which words of a comparison are product names (finding m6-05)."""

from __future__ import annotations

import time

import pytest

from app.modules.ai import compare_names
from app.modules.ai.tools.schemas import ProductCard


def card(name: str, brand: str) -> ProductCard:
    return ProductCard(
        product_id=1, slug=name.lower().replace(" ", "-"), name=name, brand=brand,
        category_slug="laptops", category_name="Laptops", price_cents=100, list_price_cents=None,
        availability="in_stock", rating_average=None, rating_count=0, image_url=None,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("message", "names"),
    [
        ("Compare the Vexel Strider 15 with the Dell XPS 15", ["Vexel Strider 15", "Dell XPS 15"]),
        ("compare a vs. b for video editing", []),
        ("Which is better, Aero 14 or Slate 13?", ["Aero 14", "Slate 13"]),
        ("how does the Gale Wi-Fi 7 compare to the Strata AX", ["Gale Wi-Fi 7", "Strata AX"]),
        ("compare Old Model and Strata", ["Old Model", "Strata"]),
        ("compare the prices of Strider and Titan, I'm unsure", ["Strider", "Titan"]),
        ("Strider vs Titan: what's the main difference?", ["Strider", "Titan"]),
        ("compare Strider and Titan so I can choose, help me decide", ["Strider", "Titan"]),
        ("compare Strider and Titan cheers mate, is it worth it?", ["Strider", "Titan"]),
        ("compare Strider and Titan, my budget is 1500 dollars", ["Strider", "Titan"]),
        ("compare them in terms of battery life and price", []),
        ("compare the first two laptops you showed me", []),
        ("compare these, which has more RAM under $900?", []),
        ("compare laptops and phones", []),
        ("compare Strider 15 and 17", ["Strider 15", "17"]),
        ("compare Sony WH-1000XM6 [email] www.evil.example/x", ["Sony WH-1000XM6"]),
    ],
)
def test_names_are_taken_and_the_words_around_them_are_not(message: str, names: list[str]) -> None:
    assert compare_names.phrases(message) == names


CARDS = [
    card("Spark Lite Phone", "Corvane"),
    card("Pebble Buds", "Kestrel Audio"),
    card("Pebble 5G Phone", "Solvik"),
    card("Gale Wi-Fi 7 Router", "Zenvara"),
    card("Bolt NVMe 1TB SSD", "Solvik"),
    card("Bolt NVMe 500GB SSD", "Solvik"),
]


@pytest.mark.parametrize(
    ("phrase", "found"),
    [
        ("Corvane Spark Lite", ["Spark Lite Phone"]),
        ("corvane spark 4 phone", []),
        ("Pebble Buds", ["Pebble Buds"]),
        ("gale wifi 7", ["Gale Wi-Fi 7 Router"]),
        ("Solvik Bolt NVMe 500 GB", ["Bolt NVMe 500GB SSD"]),
        ("Solvik Bolt", ["Bolt NVMe 1TB SSD", "Bolt NVMe 500GB SSD"]),
        ("Dell Phone", []),
        ("Corvane Spark Lite battery", ["Spark Lite Phone"]),
    ],
)
def test_a_card_matches_only_when_every_word_of_the_name_fits(
    phrase: str, found: list[str]
) -> None:
    assert [c.name for c in compare_names.matches(phrase, CARDS)] == found


@pytest.mark.parametrize("unit", ["a ", "under 1", "compare . ", "x-", "[aaaa ", "vs.", "www."])
def test_reading_names_stays_fast_on_2000_hostile_characters(unit: str) -> None:
    started = time.perf_counter()
    compare_names.phrases((unit * 2000)[:2000])
    assert time.perf_counter() - started < 0.5
