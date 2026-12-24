"""Price and brand limits are never read the wrong way round (SHOP-128)."""

from __future__ import annotations

import pytest

from app.modules.ai.limits import brands_named, price_range, without_excluded_brands

BRANDS = ["Vexel", "Arcwave", "Zentrix", "Orbit", "Nothing"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tv over $2000", (200_000, None)),
        ("a monitor over 700", (70_000, None)),
        ("at least $300", (30_000, None)),
        ("over $1k", (100_000, None)),
        ("a phone between $300 and $400", (30_000, 40_000)),
        ("between 300 and 400", (30_000, 40_000)),
        ("$300-$400 phone", (30_000, 40_000)),
        ("phones from 300 to 400 dollars", (30_000, 40_000)),
        ("phones over $500 and under $700", (50_000, 70_000)),
        ("over $500 but not over $700", (50_000, 70_000)),
        # A "not" about something else leaves the price alone.
        ("a TV, not OLED, between $500 and $1000", (50_000, 100_000)),
        ("a TV, not OLED, over $500", (50_000, None)),
        ("I don't care about the brand and want a phone over $800", (80_000, None)),
        ("no preference on brand, between $300 and $400", (30_000, 40_000)),
        ("I'm not sure what I need, something between $300 and $500", (30_000, 50_000)),
        ("not sure yet, maybe over $500", (50_000, None)),
        ("a laptop that is not too heavy over $500", (50_000, None)),
        ("laptops above 1000 dollars but below 1200 dollars", (100_000, 120_000)),
    ],
)
def test_a_lowest_price_is_read(text: str, expected: tuple[int, int | None]) -> None:
    assert price_range(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        # A budget in other words.
        *("nothing over $500", "no more than $300", "under $400"),
        *("I don't want to spend more than $500 on a phone", "can't spend over $1000"),
        *("I don\u2019t want to pay more than $500", "without going over $500"),
        "it shouldn't cost more than $800",
        *("I refuse to pay more than $500", "over $500 is too much", "avoid anything over $500"),
        "don't show me phones, tablets or laptops over $500",
        "unable to go above $700",
        *("more than $500 is out of my budget", "I can't go over $500, sorry"),
        "I'm not sure I want to spend more than $500 on a phone",
        "I'm not sure if I should spend more than $700 on a laptop",
        *("a phone that's not too much over $500", "a laptop not too far over $800"),
        "I don't want to spend, if possible, more than $500 on a phone",
        # Years, sizes and counts.
        *("phones from 2024", "between 2022 and 2024", "at least 256 gigabytes"),
        *("at least 144 hertz", "more than 200 megapixels", "more than 16 GB of RAM"),
        *("between 27 and 32 inches", "over 5 stars"),
    ],
)
def test_other_numbers_never_become_a_lowest_price(text: str) -> None:
    assert price_range(text) is None


@pytest.mark.parametrize(
    ("text", "wanted", "excluded"),
    [
        ("tablet not from Vexel", [], ["vexel"]),
        ("a TV that is not Arcwave", [], ["arcwave"]),
        ("any phone except Vexel or Arcwave", [], ["vexel", "arcwave"]),
        ("not from Vexel, Arcwave or Zentrix", [], ["vexel", "arcwave", "zentrix"]),
        (
            "not Vexel, Arcwave, Zentrix or Orbit",
            [],
            ["vexel", "arcwave", "zentrix", "orbit"],
        ),
        ("not Vexel, Arcwave is fine", ["arcwave"], ["vexel"]),
        ("neither Vexel nor Arcwave", [], ["vexel", "arcwave"]),
        ("I don\u2019t want a Vexel phone", [], ["vexel"]),
        ("I don't want to buy a Vexel", [], ["vexel"]),
        ("a Vexel phone", ["vexel"], []),
        ("neither a Vexel nor an Arcwave", [], ["vexel", "arcwave"]),
        ("not a Vexel phone or an Arcwave phone", [], ["vexel", "arcwave"]),
        ("not Vexel/Arcwave", [], ["vexel", "arcwave"]),
        ("not Vexel & Arcwave", [], ["vexel", "arcwave"]),
        ("I never buy Vexel", [], ["vexel"]),
        ("anything besides Vexel", [], ["vexel"]),
        ("not a fan of Vexel", [], ["vexel"]),
        ("I'm not a big fan of Vexel", [], ["vexel"]),
        ("anything apart from Vexel", [], ["vexel"]),
        ("not Vexel, Arcwave and Orbit are fine", ["arcwave", "orbit"], ["vexel"]),
        ("I don't have a Vexel phone, recommend a laptop", [], []),
        ("nothing too big", [], []),
        ("Nothing over $500 please", [], []),
        ("a Nothing phone", ["nothing"], []),
    ],
)
def test_brands_are_asked_for_or_ruled_out(
    text: str, wanted: list[str], excluded: list[str]
) -> None:
    assert brands_named(text, BRANDS) == (wanted, excluded)


def test_a_ruled_out_brand_does_not_turn_the_price_limit_around() -> None:
    text = without_excluded_brands("a TV, not from Vexel, over $500", BRANDS)
    assert price_range(text) == (50_000, None)
