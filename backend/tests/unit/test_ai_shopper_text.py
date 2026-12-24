"""Reading the shopper's words (findings m6-02, m6-03, m6-04, m6-08): budgets, brands, text
and count specifications, and what is left over to report."""

from __future__ import annotations

import pytest

from app.integrations.llm.mock_rules import extract_facts
from app.modules.ai import requirements, resolve
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.brands import read_brands
from app.modules.ai.budget import read_budget
from app.modules.ai.followup import continues, named_category
from app.modules.ai.leftovers import unapplied_phrases
from app.modules.ai.wording import mask, prepare


@pytest.mark.parametrize(
    ("text", "maximum", "minimum"),
    [
        ("laptop cheaper than $900", 90_000, None),
        ("no higher than 900", 90_000, None),
        ("nothing over $700", 70_000, None),
        ("I don't want to spend more than 650", 65_000, None),
        ("$800 to $1200", 120_000, 80_000),
        ("between 500 and 900 bucks", 90_000, 50_000),
        ("tablets in the $300-$500 range", 50_000, 30_000),
        ("1 grand", 100_000, None),
        ("two hundred dollars for headphones", 20_000, None),
        ("at most fifteen hundred dollars", 150_000, None),
        ("around a thousand bucks", 100_000, None),
        ("less than a hundred and fifty", 15_000, None),
        ("$1,000 or less", 100_000, None),
        ("900 max", 90_000, None),
        ("600 dollars or more", None, 60_000),
        ("nothing under $500", None, 50_000),
        ("over $500 but under $800", 80_000, 50_000),
        ("under $300 but at least $600", 30_000, 60_000),
        ("a power bank below $49.50", 4_950, None),
        ("graphics card, budget 1,250.00 USD", 125_000, None),
        ("8 cores, at least 3 ports, under 13 inches", None, None),
    ],
)
def test_budget_wording(text: str, maximum: int | None, minimum: int | None) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, found.problem) == (maximum, minimum, None)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("speakers under 100 euros", "currency"),
        ("a phone for £200", "currency"),
        ("I can spend a few hundred", "amount"),
        ("my budget is $1 500", "amount"),
        ("a budget of 1.200", "amount"),
        ("$200 more", "amount"),
        ("$0", "amount"),
    ],
)
def test_a_budget_that_cannot_be_read_is_not_guessed(text: str, problem: str) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, found.problem) == (None, None, problem)


BRANDS = [("kestrel-audio", "Kestrel Audio"), ("lumora", "Lumora"), ("vexel", "Vexel")]


@pytest.mark.parametrize(
    ("text", "include", "exclude", "unknown"),
    [
        ("a Vexel laptop", ("vexel",), (), ()),
        ("Kestrel earbuds", ("kestrel-audio",), (), ()),
        ("from Lumora or Kestrel Audio", ("kestrel-audio", "lumora"), (), ()),
        ("not a Vexel", (), ("vexel",), ()),
        ("no Vexel or Lumora please", (), ("lumora", "vexel"), ()),
        ("anything but Lumora", (), ("lumora",), ()),
        ("I don't like Vexel. Which phones are left?", (), ("vexel",), ()),
        ("I want Vexel, not Lumora", ("vexel",), ("lumora",), ()),
        ("not too heavy, from Vexel", ("vexel",), (), ()),
        ("Sony headphones", (), (), ("Sony",)),
        ("a headset for my desk", (), (), ()),
    ],
)
def test_brands_the_shopper_named(
    text: str, include: tuple[str, ...], exclude: tuple[str, ...], unknown: tuple[str, ...]
) -> None:
    found = read_brands(prepare(text), BRANDS)
    assert (found.include, found.exclude, found.unknown) == (include, exclude, unknown)


def text_attribute(key: str, name: str, *values: str) -> AttributeInfo:
    return AttributeInfo(key=key, name=name, data_type="text", values=values)


SCHEMA = [
    text_attribute("resolution", "Resolution", "1920x1080", "2560x1440", "3840x2160"),
    text_attribute("switch_type", "Switch type", "Linear", "Membrane"),
    text_attribute("ddr_generation", "Generation", "DDR4", "DDR5"),
    text_attribute("interface", "Interface", "NVMe PCIe 3.0", "NVMe PCIe 4.0", "SATA III"),
    text_attribute("hdr_format", "HDR format", "HDR10", "HDR10+"),
    AttributeInfo(key="ports", name="Ports", data_type="numeric"),
    AttributeInfo(key="capacity_gb", name="Capacity", data_type="numeric", unit="GB"),
]


@pytest.mark.parametrize(
    ("text", "key", "values"),
    [
        ("a 4K one", "resolution", ["3840x2160"]),
        ("with linear switches", "switch_type", ["Linear"]),
        ("DDR5 memory kit", "ddr_generation", ["DDR5"]),
        ("it has to be NVMe", "interface", ["NVMe PCIe 3.0", "NVMe PCIe 4.0"]),
        ("with HDR10+", "hdr_format", ["HDR10+"]),
        ("linear or membrane", "switch_type", ["Linear", "Membrane"]),
        ("not membrane", "switch_type", ["Linear"]),
    ],
)
def test_text_specifications_use_the_catalogs_values(
    text: str, key: str, values: list[str]
) -> None:
    found = {c.key: c for c in requirements.derive(text, SCHEMA)}
    assert found[key].values == values


@pytest.mark.parametrize(
    ("text", "key", "minimum", "maximum"),
    [
        ("32 GB or more", "capacity_gb", 32, None),
        ("less than 64 GB", "capacity_gb", None, 63.999),
        ("under $900 with 16 GB", "capacity_gb", 16, None),
        ("between 16 and 32 GB", "capacity_gb", 16, 32),
        ("at least 3 ports", "ports", 3, None),
    ],
)
def test_numeric_specifications(
    text: str, key: str, minimum: float | None, maximum: float | None
) -> None:
    found = {c.key: c for c in requirements.derive(text, SCHEMA)}
    assert (found[key].minimum, found[key].maximum) == (minimum, maximum)


def test_contradictions_are_named_not_resolved() -> None:
    read = requirements.read("a linear and membrane keyboard", SCHEMA)
    assert read.conflicts == ["Switch type"]
    assert "switch_type" not in read.constraints
    both = requirements.read("at least 64 GB and at most 16 GB", SCHEMA)
    assert both.conflicts == ["Capacity"]


def test_a_fourth_requirement_is_reported_not_dropped() -> None:
    result = requirements.resolve("4K, linear, DDR5 and NVMe", SCHEMA, trusted=[], proposed=[])
    assert len(result.applied) == 3
    assert len(result.unapplied) == 1


def test_leftover_words_are_bounded_plain_words() -> None:
    assert unapplied_phrases("i need one with a fingerprint reader") == ["fingerprint reader"]
    assert unapplied_phrases("<img src=x onerror=alert(2)> please") == []
    assert len(unapplied_phrases(" and ".join(f"wish{c * 3}" for c in "abcdefghij"))) == 6
    assert unapplied_phrases("x" * 4000) == []
    assert unapplied_phrases("for video editing and travel") == []  # a use, not a specification


CATEGORIES = [("laptops", "Laptops"), ("memory", "Memory"), ("monitors", "Monitors"),
              ("storage", "Storage"), ("headphones", "Headphones")]  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "with at least 16GB RAM",
        "with 32 GB RAM",
        "with more RAM",
        "with more storage",
        "at least 1 TB storage",
        "with a better display",
        "4K display",
    ],
)
def test_a_part_of_the_product_is_not_another_product(text: str) -> None:
    assert named_category(prepare(text), CATEGORIES, has_previous=True) is None


def test_the_part_is_the_product_when_nothing_was_asked_before() -> None:
    assert named_category("i need 32 gb of ram", CATEGORIES, has_previous=False) == "memory"
    assert continues("headphones please", "headphones", "laptops", {}) is False
    assert continues("i meant headphones", "headphones", "laptops", {}) is True


def test_the_cheapest_is_a_price_order_and_mouse_means_mice() -> None:
    assert resolve.CHEAPEST.search("cheapest wireless mouse")
    mice = [("mice", "Mice")]
    assert resolve.infer_category("cheapest wireless mouse", mice) == "mice"
    assert resolve.wants_cheaper("cheaper than $900") is False
    assert mask("abc", [(0, 1)]) == "|bc"


def test_the_mock_does_not_name_the_shoppers_own_device() -> None:
    assert extract_facts("a charger to power my laptop")["category"] == "chargers"
    assert "do not have" in extract_facts("what is a zorp")["explanation"]
    assert extract_facts("recommend " + "a" * 41)["keywords"] == ["recommend"]


@pytest.mark.parametrize(
    ("text", "dollars"),
    [("one thousand five hundred dollars", 1500), ("under two thousand five hundred", 2500),
     ("under two thousand, five hundred dollars", 2500), ("fifteen hundred bucks", 1500),
     ("under a thousand two hundred", 1200), ("twelve hundred and fifty dollars", 1250),
     ("one and a half thousand dollars", 1500), ("a thousand and a half dollars", 1500),
     ("two hundred and fifty dollars", 250), ("a grand and a half", 1500),
     ("two and a half grand", 2500)],
)  # fmt: skip
def test_compound_spelled_amounts(text: str, dollars: int) -> None:
    assert read_budget(text).max_cents == dollars * 100


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [("between one hundred and two hundred dollars", 100, 200),
     ("between one thousand and fifteen hundred dollars", 1000, 1500),
     ("from one thousand to two thousand dollars", 1000, 2000)],
)  # fmt: skip
def test_two_spelled_amounts_stay_two_amounts(text: str, low: int, high: int) -> None:
    budget = read_budget(text)
    assert (budget.min_cents, budget.max_cents) == (low * 100, high * 100)


@pytest.mark.parametrize(
    "text",
    ["a tv for 2 people", "laptop for 2025", "gpu for 1080", "charger for iphone 15",
     "monitor at least 1000 nits", "over 120 reviews", "storage at least 512",
     "battery over 5000", "a case for 2 phones", "show me 3 laptops"],
)  # fmt: skip
def test_model_numbers_counts_and_sizes_are_not_prices(text: str) -> None:
    budget = read_budget(text)
    assert (budget.max_cents, budget.min_cents, budget.problem) == (None, None, None)
