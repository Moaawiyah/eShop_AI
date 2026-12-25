"""Which catalog products a comparison names (finding m6-05), over the whole demo catalog.

Both directions are measured: ordinary words around two names never become a product that "was
not found", and a product that is not there is never replaced by another."""

from __future__ import annotations

import time
from collections.abc import Sequence

import pytest

from app.modules.ai.compare_index import MAX_TOKENS, SHOWN_CHOICES, NameIndex
from app.modules.ai.compare_match import MAX_PARTS, MAX_WORDS, Kind, Mention, read
from app.modules.ai.compare_names import Word
from app.modules.ai.gateway import ProductName
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.domain import ProductStatus

DATASET = load_demo_dataset()
ACTIVE = [p for p in DATASET.products if p.status is ProductStatus.ACTIVE]
INDEX = NameIndex([ProductName(p.slug, p.name, p.brand) for p in ACTIVE])
AERO, TITAN = "Lumora Aero 14 Ultrabook", "Orbiton Titan 17 Gaming Laptop"
BASE = f"compare {AERO} and {TITAN}"
ENDINGS = [
    "before I order",
    "before I buy",
    "before buying",
    "thx",
    "ty",
    "pls",
    "asap",
    "today",
    "tonight",
    "right now",
    "now",
    "again",
    "instead",
    "quickly",
    "real quick",
    "as a gift",
    "as a gift for my dad",
    "at work",
    "while travelling",
    "just curious",
    "if possible",
    "if you can",
    "when you can",
    "lol",
    "thank you so much",
    "thanks a lot",
    "for work",
    "for school",
    "for my son",
    "for gaming",
    "for me",
    "too",
    "as well",
    "please and thank you",
    "side by side please",
    "in detail",
    "briefly",
    "in a table",
    "overall",
    "spec by spec",
    "performance wise",
    "value for money",
    "which wins?",
    "what do you think?",
    "any recommendation?",
    "I can't decide",
    "I'm torn",
    "my friend has one of them",
    "we need one for the office",
    "and tell me which to get",
    "and recommend one",
    "so I can decide",
    "no rush",
    "worth the extra money?",
    "what would you pick?",
    "which should I get",
    "is the price difference justified",
    "do they come with a warranty?",
    "are they in stock?",
    "do they have good webcams?",
    "how heavy are they?",
    "which has more storage?",
    "which one has a nicer screen?",
    "I mostly browse the web",
]
LEAD_INS = [
    "Hey,",
    "hi!",
    "yo",
    "ok now",
    "now",
    "also",
    "actually",
    "great, now",
    "cool. now",
    "could you please",
    "can you",
    "i wanna",
    "let's",
    "I'd like to",
    "quick question:",
    "one more:",
    "next,",
    "so",
    "alright",
    "thanks. now",
    "perfect, then",
    "hmm,",
    "before I decide,",
    "for my new job,",
    "as a student,",
]
PAIRS = [
    (AERO, TITAN),
    ("Zenvara Slate 13 Ultrabook", "Vexel Strider 15 Gaming Laptop"),
    ("Helion Works Strata AX Router", "Zenvara Gale Wi-Fi 7 Router"),
    ("Kestrel Audio Pebble Buds", "Orbiton Air Pro Earbuds"),
]
ABSENT = [
    "Dell XPS 15", "dell xps", "MacBook Air", "macbook air", "Sony WH-1000XM6", "Zorblatt 9000",
    "Zorblatt Quantum", "Lumora Aero 15 Ultrabook", "lumora aero 15", "Lumora Arrow 14",
    "lumora arrow 14", "Lumoar Aero", "Vexel Strider 16", "vexel strider 16", "Old Model",
    "Corvane Spark 4 Phone", "Galaxy S25", "iphone 17", "Zorblatt",
]  # fmt: skip
UNCLEAR = ["zorblatt aero", "the slate", "Vexel", "17"]


def kinds(mentions: list[Mention]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for mention in mentions:
        named = mention.label if mention.kind is not Kind.FOUND else mention.products[0].name
        out.setdefault(mention.kind.value, []).append(named)
    return out


def wrong(message: str, pair: tuple[str, str]) -> str | None:
    """A problem with a message naming two existing products, or None."""
    said = read(message, INDEX).mentions
    found = [m.products[0].name for m in said if m.kind is Kind.FOUND]
    missing = [m.label for m in said if m.kind is Kind.MISSING]
    notes = [m.label for m in said if m.kind is not Kind.FOUND]
    if found != list(pair) or missing or notes:
        return f"{message!r}: found {found}, missing {missing}, notes {notes}"
    return None


@pytest.mark.parametrize("lower", [False, True])
@pytest.mark.parametrize("ending", ENDINGS)
def test_an_ending_never_hides_or_invents_a_product(ending: str, lower: bool) -> None:
    for a, b in PAIRS:
        message = f"compare {a} and {b} {ending}"
        assert wrong(message.lower() if lower else message, (a, b)) is None


@pytest.mark.parametrize("lower", [False, True])
@pytest.mark.parametrize("lead", LEAD_INS)
def test_a_lead_in_never_hides_or_invents_a_product(lead: str, lower: bool) -> None:
    for a, b in PAIRS:
        message = f"{lead} compare {a} and {b}"
        assert wrong(message.lower() if lower else message, (a, b)) is None


@pytest.mark.parametrize("ending", ["", " thx", " before I buy", " today"])
@pytest.mark.parametrize("absent", ABSENT)
def test_a_product_that_is_not_there_is_said_so_and_never_replaced(
    absent: str, ending: str
) -> None:
    for message in (
        f"compare {TITAN} and {absent}{ending}",
        f"Compare {absent} with the {TITAN}{ending}",
    ):
        said = kinds(read(message, INDEX).mentions)
        assert said.get("found") == [TITAN], (message, said)
        assert said.get("missing") == [absent], (message, said)


UNSEEN = [
    "cheers mate", "by Friday", "b4 i get one", "my boss is waiting", "which is the Better Deal?",
    "Black Friday is coming", "I use Windows 11", "I have 2 kids", "for Year 12", "Gracias",
    "much appreciated", "kind regards, Sam", "does either run Linux?", "got 1500 to spend",
    "the RTX ones", ". Sent from me", "idk which tbh", "pretty please", "im confused",
]  # fmt: skip


@pytest.mark.parametrize("ending", UNSEEN)
def test_other_talk_after_the_names_invents_no_missing_product(ending: str) -> None:
    for a, b in PAIRS:
        for message in (f"compare {a} and {b} {ending}", f"compare {a} and {b}. {ending}"):
            said = read(message, INDEX).mentions
            assert [m.products[0].name for m in said if m.kind is Kind.FOUND] == [a, b], message
            assert [m.label for m in said if m.kind is Kind.MISSING] == [], message


@pytest.mark.parametrize("variant", ["2", "Pro", "Max", "32GB"])
def test_another_model_of_a_full_name_is_not_taken_for_it(variant: str) -> None:
    said = read(f"compare {TITAN} and {AERO} {variant}", INDEX).mentions
    assert [m.products[0].name for m in said if m.kind is Kind.FOUND] == [TITAN], kinds(said)


@pytest.mark.parametrize("unclear", UNCLEAR)
def test_words_that_do_not_pick_one_product_are_asked_about(unclear: str) -> None:
    said = read(f"compare {TITAN} and {unclear}", INDEX).mentions
    assert [m.products[0].name for m in said if m.kind is Kind.FOUND] == [TITAN]
    assert [m.kind in (Kind.SEVERAL, Kind.UNSURE) for m in said[1:]] == [True], kinds(said)


@pytest.mark.parametrize(
    "message",
    [
        "compare laptops", "compare them", "compare these two for video editing",
        "compare the first two", "Compare X for me please", "compare phones under $500",
        "compare these, do they have wireless charging?", "Compare them. Thank You",
        "compare a vs. b for video editing", "compare them in terms of battery life and price",
        "compare the first two laptops you showed me", "compare laptops and phones",
        "compare these, which has more RAM under $900?",
    ],
)  # fmt: skip
def test_a_request_without_names_reports_nothing(message: str) -> None:
    assert [m for m in read(message, INDEX).mentions if m.kind is Kind.MISSING] == []


@pytest.mark.parametrize(
    ("message", "names"),
    [
        (f"can u compare {AERO.lower()} n {TITAN.lower()}", [AERO, TITAN]),
        ("compare lumora aero and orbiton titan 17", [AERO, TITAN]),
        ("Aero 14 vs Titan 17", [AERO, TITAN]),
        ("compare Solvik Bolt NVMe 1 TB and Corvane Drift SATA 500 GB",
         ["Solvik Bolt NVMe 1TB SSD", "Corvane Drift SATA 500GB SSD"]),
        ("compare Zenvara Gale wifi 7 and Strata AX",
         ["Zenvara Gale Wi-Fi 7 Router", "Helion Works Strata AX Router"]),
    ],
)  # fmt: skip
def test_names_are_found_however_they_are_written(message: str, names: list[str]) -> None:
    assert kinds(read(message, INDEX).mentions) == {"found": names}


def test_redaction_marks_and_links_are_never_read_as_names() -> None:
    said = read(f"compare {TITAN} and Sony WH-1000XM6 [email] www.evil.example/x", INDEX).mentions
    assert kinds(said) == {"found": [TITAN], "missing": ["Sony WH-1000XM6"]}


@pytest.mark.parametrize(
    "unit",
    ["a ", "under 1", "compare . ", "x-", "[aaaa ", "vs.", "www.", "Aero ", "A B ", "1 ", "x9,"],
)
def test_reading_names_stays_fast_on_2000_hostile_characters(unit: str) -> None:
    started = time.perf_counter()
    read((unit * 2000)[:2000], INDEX)
    assert time.perf_counter() - started < 0.5


# Work per message must not grow with the catalog, and must be bounded for any message.
# Counted, not timed, so that a slow runner cannot fail it.


def synthetic(count: int) -> NameIndex:
    """`count` products that share their words, as a large catalog does."""
    brands, series = ("Lumora", "Orbiton", "Vexel", "Zenvara"), ("Aero", "Titan", "Slate", "Bolt")
    return NameIndex(
        [
            ProductName(f"p{n}", f"{brands[n % 4]} {series[n // 4 % 4]} {n} Laptop", brands[n % 4])
            for n in range(count)
        ]
    )


HOSTILE = [
    "compare " + "Zq9, " * 400,
    "compare " + ", ".join(f"Zq{n}" for n in range(400)),
    "compare " + ", ".join(f"Lumora Aero {n}" for n in range(200)),
    "compare " + ", ".join(f"Aero {n}" for n in range(300)),
    "compare " + "lumora aero " * 160,
    "compare " + "a.b." * 500,
]


@pytest.mark.parametrize("number", range(len(HOSTILE)))
def test_the_work_is_bounded_and_does_not_grow_with_the_catalog(
    number: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    fitting = NameIndex.fitting

    def counted(index: NameIndex, words: Sequence[Word]) -> list[ProductName]:
        calls.append(len(words))
        return fitting(index, words)

    monkeypatch.setattr(NameIndex, "fitting", counted)
    message = HOSTILE[number][:2000]
    work = []
    for index in (synthetic(100), synthetic(20_000)):
        calls.clear()
        read(message, index)
        assert len(calls) <= MAX_PARTS
        assert max(calls, default=0) <= MAX_WORDS
        work.append(index.compared)
    assert work[1] <= MAX_PARTS * SHOWN_CHOICES + MAX_TOKENS
    assert abs(work[1] - work[0]) <= MAX_PARTS * SHOWN_CHOICES


def test_names_left_unread_are_reported() -> None:
    many = "compare " + ", ".join(f"Zorblatt {n}00x" for n in range(30))
    assert read(many, INDEX).left_out
    assert not read(BASE, INDEX).left_out
    assert not read("compare " + "Zorblatt 9000, " * 100, INDEX).left_out  # one name, repeated


def test_an_incomplete_index_never_says_a_product_is_missing() -> None:
    index = NameIndex([ProductName(p.slug, p.name, p.brand) for p in ACTIVE], complete=False)
    said = read(f"compare {TITAN} and Zorblatt 9000", index).mentions
    assert [m.kind for m in said] == [Kind.FOUND]


def test_product_names_are_cleaned_like_tool_output() -> None:
    index = NameIndex([ProductName("x", "Lumora <|im_start|> Aero\u202e 14", "```Lumora")])
    assert index.products == [ProductName("x", "Lumora Aero 14", "Lumora")]


@pytest.mark.parametrize(
    "signature",
    [
        "Sent from my iPhone", "sent from my iPad", "Sent from my Samsung Galaxy S9",
        "Sent via my Android phone", "Get Outlook for iOS", "Sent with Proton Mail secure email",
    ],
)  # fmt: skip
def test_a_mail_signature_is_not_a_product(signature: str) -> None:
    for message in (f"{BASE} {signature}", f"{BASE}. {signature}", f"{BASE}\n\n{signature}"):
        said = read(message, INDEX).mentions
        assert [m.products[0].name for m in said] == [AERO, TITAN], (message, kinds(said))


# A comparison must not look complete when an item was passed over, nor take a near name for the
# product without a word (finding m6-05).


def noted(mentions: list[Mention]) -> str:
    return " | ".join(m.label.lower() for m in mentions if m.kind is not Kind.FOUND)


@pytest.mark.parametrize(
    "item", ["Zorblatt", "zorblatt", "the Framework", "Pixelbook", "steam deck", "surface laptop",
             "ThinkPad", "Gram Ultra", "Chromebook Duet", "iPad"],
)  # fmt: skip
def test_every_unmatched_item_of_a_list_is_mentioned(item: str) -> None:
    name = item.lower().removeprefix("the ").removesuffix(" laptop")
    for message in (
        f"compare {AERO}, {item} and {TITAN} please",
        f"compare {AERO} and {item}",
        f"compare {AERO} and {TITAN} and also {item}",
        f"compare {AERO.lower()}, {item.lower()} and {TITAN.lower()}",
    ):
        said = read(message, INDEX).mentions
        assert name in noted(said), (message, kinds(said))


@pytest.mark.parametrize(
    ("near", "word"),
    [
        ("Lumora Aero 14 Carbon", "carbon"), ("lumora aero 14 carbon", "carbon"),
        ("lumora aero 14 touch", "touch"), ("Lumora Aero 14 refurbished", "refurbished"),
        ("vexel strider 15 ti", "ti"), ("Vexel Strider 15 Gaming Laptop Elite", "elite"),
        ("Lumora Aero 14s", "14s"), ("Lumora Aero 14 (2024)", "2024"),
        ("Corvane Drift NVMe 500GB SSD", "nvme"), ("Lumora Aero 14 Ultrabook Pro", "pro"),
    ],
)  # fmt: skip
def test_a_near_name_is_never_taken_without_a_word(near: str, word: str) -> None:
    said = read(f"compare {near} and {TITAN}", INDEX).mentions
    assert word in noted(said), kinds(said)


@pytest.mark.parametrize("near", ["Lumora Aero 14s", "Corvane Drift NVMe 500GB SSD"])
def test_a_contradicting_variant_is_asked_about_and_not_compared(near: str) -> None:
    said = read(f"compare {near} and {TITAN}", INDEX).mentions
    assert [m.products[0].name for m in said if m.kind is Kind.FOUND] == [TITAN], kinds(said)
    assert [m.kind for m in said if m.kind is not Kind.FOUND] == [Kind.UNSURE], kinds(said)


@pytest.mark.parametrize(
    ("message", "names"),
    [
        (f"Which is better, {AERO} or {TITAN}?", [AERO, TITAN]),
        (f"how does the {AERO} compare to the {TITAN}", [AERO, TITAN]),
        (f"compare the prices of {AERO} and {TITAN}, I'm unsure", [AERO, TITAN]),
        ("compare Corvane Spark Lite and Titan 17", ["Corvane Spark Lite Phone", TITAN]),
    ],
)
def test_other_ways_of_asking_find_both(message: str, names: list[str]) -> None:
    assert kinds(read(message, INDEX).mentions) == {"found": names}


def test_a_lone_number_in_a_list_is_mentioned() -> None:
    said = read("compare Strider 15 and 17", INDEX).mentions
    assert noted(said) == "17", kinds(said)
