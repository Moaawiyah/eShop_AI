"""Which genuine product a shopper names (SHOP-128): fictional names, pure text rules."""

from __future__ import annotations

import time

import pytest

from app.modules.ai.intent import IntentKind
from app.modules.ai.limits import brands_named, price_range
from app.modules.ai.name_parts import CatalogName
from app.modules.ai.named import (
    Found,
    identify,
    identify_all,
    inside_code,
    is_exact,
    product_line,
    ruled_out,
)
from app.modules.ai.nodes_named import shopper_limits
from app.modules.ai.product_lines import asks_for_line, wish_for_line
from app.modules.ai.refusal import asks_for_reviews, asks_for_service
from app.modules.ai.requirements import named_values
from app.modules.ai.state import Conversation, StoredIntent
from app.modules.ai.turn import TurnState

NAMES = [
    CatalogName.of(name.lower().replace(" ", "-"), name, brand)
    for name, brand in [
        ("Vexel Strider 7 Pro", "Vexel"),
        ("Vexel Strider 7 (128 GB)", "Vexel"),
        ("Vexel Strider 7 Pro Fold Smartphone", "Vexel"),
        ("Vexel VX-900XM Wireless Headphones", "Vexel"),
        ("Vexel Slate 13-inch (V4, 2025)", "Vexel"),
        ("Vexel Slate 13-inch (V2, 2022)", "Vexel"),
        ("Vexel PV2466 Monitor", "Vexel"),
        ("Vexel PV2466-2K Monitor", "Vexel"),
        ("Vexel Flip 7", "Vexel"),
        ("Vexel 30W USB-C Charger", "Vexel"),
        ("Vexel Core i7-7700 Processor", "Vexel"),
        ("Arcwave Nova Series X", "Arcwave"),
        ("Arcwave Switch", "Arcwave"),
        ("Arcwave Switch 2", "Arcwave"),
        ("Arcwave Switch 2 Pro Controller", "Arcwave"),
        ("Arcwave Switch OLED Model", "Arcwave"),
        ("Arcwave GX 5090 Graphics Card", "Arcwave"),
        ("Zentrix PRO MAX 271 Monitor", "Zentrix"),
        ("Zentrix Tower Z2 Desktop", "Zentrix"),
        ("Zentrix ZT65C5 TV", "Zentrix"),
        ("Zentrix Core 7950X3D Processor", "Zentrix"),
        ("Zentrix Orbit 14 Pro Max", "Zentrix"),
        ("Zentrix Book Gen 6 Laptop", "Zentrix"),
    ]
]


def named(text: str) -> list[str]:
    return [m.name.name for m in identify(text, NAMES).matches]


@pytest.mark.parametrize("name", [n.name for n in NAMES])
@pytest.mark.parametrize(
    "question", ["{}", "Do you have the {}?", "how much is the {}", "Is the {} in stock?"]
)
def test_every_catalog_name_finds_itself_first(name: str, question: str) -> None:
    assert named(question.format(name))[0] == name
    assert named(question.format(name).lower())[0] == name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Is the Strider 7 in stock?", "Vexel Strider 7 (128 GB)"),  # not "7 in(ches)"
        ("price of strider7 pro", "Vexel Strider 7 Pro"),
        ("How much does the Strider 7 Pro Fold cost?", "Vexel Strider 7 Pro Fold Smartphone"),
        ("price of vx 900xm", "Vexel VX-900XM Wireless Headphones"),
        ("the VX900XM please", "Vexel VX-900XM Wireless Headphones"),
        ("how much is a gx5090", "Arcwave GX 5090 Graphics Card"),
        ("Tell me about the PV2466", "Vexel PV2466 Monitor"),
        ("Tell me about the PV2466-2K", "Vexel PV2466-2K Monitor"),
        ("Is the Arcwave Switch 2 in stock?", "Arcwave Switch 2"),
        ("Slate V2", "Vexel Slate 13-inch (V2, 2022)"),
        ("my old Strider 7 broke", "Vexel Strider 7 (128 GB)"),
        ("Strider 7 5G", "Vexel Strider 7 (128 GB)"),
        ("Flip 7", "Vexel Flip 7"),
    ],
)
def test_the_named_product_is_found_however_it_is_written(text: str, expected: str) -> None:
    assert named(text)[0] == expected


@pytest.mark.parametrize(
    "text",
    [
        "Recommend a 4K monitor with USB-C",
        "laptop with 16 GB RAM under $1000",
        "27 inch monitor 144 Hz",
        "Suggest a cheap wireless mouse",
        "WiFi 7 router",
        "DDR5 memory 32GB",
        "What is the best gaming laptop?",
        "55 inch TV",
        "a phone between $300 and $400",
        "core i7 laptop",
        "laptop with a GX 5090",
        "tablet not from Vexel",
        "Which laptop is most popular?",
        *("ZT TV", "a zt monitor"),
    ],
)
def test_requirements_are_not_product_names(text: str) -> None:
    assert identify(text, NAMES) == Found()


@pytest.mark.parametrize(
    "text",
    [
        *("Strider 7 Ultra", "Strider 8", "Vexel VX-900XM9", "Arcwave Switch 3", "Nova Series Z"),
        *("GX 6090", "AeroPhone 99 from Zentrix"),
        # Words left over from another product never make an unrelated one the answer.
        *("Strider 8 Pro Max", "Do you have the Nova Z2?", "ZT77C5", "Zentrix 7950X"),
        *("Orbit 14 Pro", "Slate 15-inch", "Strider 7 Flip"),
    ],
)
def test_an_absent_model_is_missing_and_never_replaced(text: str) -> None:
    assert identify(text, NAMES) == Found(missing=True)


@pytest.mark.parametrize(
    ("text", "names", "rest"),
    [
        ("a phone, not the Strider 7", ["Vexel Strider 7 (128 GB)"], "a phone"),
        ("a phone that is not bad", [], "a phone that is not bad"),
        ("There is no Strider 7 here?", [], "There is no Strider 7 here?"),
        ("a phone, no Strider 7", ["Vexel Strider 7 (128 GB)"], "a phone"),
        (
            "a phone except the Strider 7 & GX 5090",
            ["Vexel Strider 7 (128 GB)", "Arcwave GX 5090 Graphics Card"],
            "a phone",
        ),
        ("Why not the Strider 7?", [], "Why not the Strider 7?"),
        ("not the Strider 7 but the GX 5090", ["Vexel Strider 7 (128 GB)"], "but the gx 5090"),
        ("not the Strider 7 under $300", ["Vexel Strider 7 (128 GB)"], "under $300"),
        ("not the Strider 99", [], "not the Strider 99"),
        (
            "I don't want the Strider 7 or the GX 5090, another phone",
            ["Vexel Strider 7 (128 GB)", "Arcwave GX 5090 Graphics Card"],
            "i , , another phone",
        ),
        ("Do you not have the Strider 7?", [], "Do you not have the Strider 7?"),
        ("Could not find the Strider 7, any left?", [], "Could not find the Strider 7, any left?"),
        ("a phone other than the Vexel Strider 7", ["Vexel Strider 7 (128 GB)"], "a phone"),
        (
            "a phone, not a Strider",
            [n.name for n in NAMES if "Strider" in n.name],
            "a phone",
        ),
    ],
)
def test_products_and_lines_can_be_ruled_out(text: str, names: list[str], rest: str) -> None:
    slugs, remaining = ruled_out(text, NAMES)
    assert slugs == [n.slug for n in NAMES if n.name in names]
    assert " ".join(remaining.split()).strip(" ,") == rest


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("What monitor works with the Nova Series X?", Found()),
        ("a charger for my Strider 7", Found()),
        ("a case for my Strider 7", Found(missing=True)),  # not sold here
        ("Strider 7 cases", Found(missing=True)),
        ("Strider 7 charger", Found()),
        ("a webcam for my Strider 7", Found(missing=True)),  # not sold here
    ],
)
def test_a_product_that_is_only_context_is_not_the_answer(text: str, expected: Found) -> None:
    assert identify(text, NAMES) == expected


def test_a_bare_size_and_a_type_word_choose_the_product() -> None:
    slates = [n for n in NAMES if n.name.startswith("Vexel Slate")]
    assert [m.name for m in identify("vexel slate 13", NAMES).matches] == slates
    names = [
        CatalogName.of("bank", "Vexel 737 Power Bank", "Vexel"),
        CatalogName.of("charger", "Vexel 737 Prime Charger", "Vexel"),
    ]
    assert identify("Vexel 737 charger price", names).matches[0].name.slug == "charger"


def test_a_product_line_is_found_without_a_model() -> None:
    line = product_line("I want the cheapest Strider", NAMES)
    assert line == ("Strider", [n.slug for n in NAMES if "Strider" in n.name])
    assert product_line("striders under $500", NAMES) == line
    assert product_line("the best gaming laptop", NAMES) is None
    assert product_line("I want to switch to a better phone", NAMES) is None  # a common word
    switch = product_line("the cheapest Switch", NAMES)
    assert switch is not None
    assert switch[0] == "Switch"
    for text in (
        *("cheapest switch", "switch consoles", "new switch under $300", "a switch under $400"),
        *("do you sell the switch?", "which switch should I buy?"),
    ):
        assert product_line(text, NAMES) == switch, text
    for text in ("what is a switch?", "the best switch layout", "a network switch"):
        assert product_line(text, NAMES) is None, text


def test_a_ruled_out_line_is_not_searched() -> None:
    written = "a phone, not a Strider"
    slugs, text = ruled_out(written, NAMES)
    assert slugs == [n.slug for n in NAMES if "Strider" in n.name]
    assert product_line(text, NAMES, written) is None


def test_a_part_that_no_filter_covers_is_recognised() -> None:
    assert inside_code("a laptop with a GX 5090")
    assert not inside_code("a laptop with 16 GB RAM and USB-C")
    assert not inside_code("the GX 5090")


def test_one_product_is_meant_only_without_an_equal_match() -> None:
    assert is_exact(identify("Strider 7", NAMES).matches)
    assert is_exact(identify("Slate V4", NAMES).matches)
    assert not is_exact(identify("Vexel Slate 13-inch", NAMES).matches)


@pytest.mark.parametrize(
    ("text", "expected", "missing"),
    [
        ("Compare the Strider 7 Pro and the GX 5090", [0, 16], False),
        ("Which is better, the GX 5090 or the Strider 7?", [16, 1], False),
        ("Strider 7 Pro vs Strider 7 Pro Fold", [0, 2], False),
        ("Compare the Strider 7 and the Strider 9", [1], True),
        ("compare the first two", [], False),
        ("PV2466 vs Flip 7", [6, 8], False),
        ("Strider 7 vs 9", [1], True),
    ],
)
def test_every_product_of_a_comparison_is_found(
    text: str, expected: list[int], missing: bool
) -> None:
    found, absent = identify_all(text, NAMES, 4)
    assert ([n.name for n in found], absent) == ([NAMES[i].name for i in expected], missing)


def test_a_ruled_out_brand_stays_out_in_a_follow_up() -> None:
    earlier = StoredIntent(kind=IntentKind.RECOMMEND, exclude_brands=["vexel"])
    conversation = Conversation(created_at=0, touched_at=0, last_intent=earlier)

    def limits(text: str) -> TurnState:
        return shopper_limits({"text": text, "conversation": conversation}, ["Vexel", "Arcwave"])

    assert limits("show me cheaper ones")["exclude_brands"] == ["vexel"]
    assert "exclude_brands" not in limits("cheaper ones from Vexel")
    assert "exclude_brands" not in limits("a new question")
    assert limits("not Arcwave either")["exclude_brands"] == ["arcwave", "vexel"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Which headphones have the best reviews?", True),
        ("the phone with the highest rating", True),
        ("What do customers say about it?", True),
        ("give it 5 stars", True),
        ("how many stars does it have", True),
        ("is it any good according to buyers?", True),
        ("Which laptop is most popular?", True),
        ("What is the energy rating of this TV?", False),
        ("Recommend a laptop under $1000", False),
        ("What is the IP rating?", False),
    ],
)
def test_questions_about_reviews_are_recognised(text: str, expected: bool) -> None:
    assert asks_for_reviews(text) is expected


@pytest.mark.parametrize("unit", ["1,", "1 ", "$1,", "9.9.", "a1-", "strider 7 ", "not ", "9"])
def test_hostile_input_is_read_in_linear_time(unit: str) -> None:
    started = time.perf_counter()
    hostile = (unit * 20_000)[:20_000]  # the largest message the settings allow
    identify(hostile, NAMES)
    identify_all(hostile, NAMES, 4)
    price_range(f"over {hostile}")
    brands_named(hostile, ["Vexel"])
    assert time.perf_counter() - started < 1  # it took 4 s before the amount was bounded


def test_common_names_become_catalog_values() -> None:
    found = {c.key: c.values for c in named_values("an OLED 4K TV")}
    assert found == {"resolution": ["3840 x 2160"], "panel_type": ["OLED", "QD-OLED"]}
    assert [c.values for c in named_values("Wi-Fi 7 router")] == [["Wi-Fi 7"]]
    assert named_values("a TV, not OLED") == []
    assert named_values("a laptop") == []
    assert [(c.key, c.values) for c in named_values("wired mouse")] == [("wireless", ["false"])]


def test_not_wired_means_wireless() -> None:
    for text in (
        *("a mouse that is not wired", "non-wired keyboard", "I don't want a wired mouse"),
        *("it isn't wired", "I do not want a wired mouse", "anything but wired"),
    ):
        assert [(c.key, c.values) for c in named_values(text)] == [("wireless", ["true"])]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("do you deliver to Germany?", True),
        ("what is your return policy?", True),
        ("Is there a warranty period?", True),
        ("a charger with USB-C power delivery", False),
        ("do you have the Strider 7", False),
    ],
)
def test_questions_about_shop_services_are_recognised(text: str, expected: bool) -> None:
    assert asks_for_service(text) is expected


def test_an_unused_exclusion_is_not_stored() -> None:
    """The previous release rejects unknown fields, so it must not see an empty one."""
    plain = StoredIntent(kind=IntentKind.RECOMMEND)
    assert "exclude_brands" not in plain.model_dump_json()
    used = StoredIntent(kind=IntentKind.RECOMMEND, exclude_brands=["vexel"])
    assert StoredIntent.model_validate_json(used.model_dump_json()) == used


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Which Strider has the best display?", True),
        ("Strider 7 Pro under $500", True),
        ("a Strider charger", False),
        ("Strider 7 charger", False),
        ("Strider 7 Pro charger", False),
        ("a charger for my Strider 7", False),
    ],
)
def test_an_accessory_for_a_line_is_not_a_search_for_the_line(text: str, expected: bool) -> None:
    categories = [("chargers", "Chargers"), ("smartphones", "Smartphones")]
    assert asks_for_line(text, ("Strider", []), categories) is expected


def test_a_list_of_lines_is_ruled_out_as_a_whole() -> None:
    slugs, _ = ruled_out("I don't want a Strider, Slate or Switch", NAMES)
    lines = ("Strider", "Slate", "Switch")
    assert set(slugs) == {n.slug for n in NAMES if any(line in n.name for line in lines)}


@pytest.mark.parametrize(
    ("text", "wish"),
    [
        ("a mouse for my Strider", "a mouse"),
        ("which cable fits the Strider 7", "which cable"),
        ("a charger that works with a Strider", "a charger that works"),
        ("the cheapest Strider", None),
        ("a phone for my mum, maybe a Strider", None),
        ("Is the Strider good for school?", None),
    ],
)
def test_the_wish_is_what_stands_before_the_line(text: str, wish: str | None) -> None:
    assert wish_for_line(text, ("Strider", [])) == wish
