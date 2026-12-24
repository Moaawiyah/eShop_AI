"""Multi-turn conversations through the real understanding and search nodes, without a database
(`assistant_fakes`): brands, sizes, budgets, components and what a follow-up keeps."""

from __future__ import annotations

import pytest

from app.integrations.llm import mock_rules
from tests.unit.assistant_fakes import Chat, Turn

LAPTOPS = "laptop under $1500"


def say(*messages: str) -> Turn:
    chat = Chat()
    turns = [chat.say(message) for message in messages]
    return turns[-1]


def brands_of(turn: Turn) -> set[str]:
    return {card.brand for card in turn.shown}


def test_a_follow_up_keeps_category_budget_brand_and_specifications() -> None:
    turn = say("Vexel laptop under $2000", "at least 16 GB RAM", "and at least 512 GB storage")
    assert turn.category == "laptops"
    assert turn.state["budget_cents"] == 200_000
    assert turn.filters() == {"ram_gb": (16, None, []), "storage_gb": (512, None, [])}
    assert turn.shown
    assert brands_of(turn) == {"Vexel"}
    assert all(card.price_cents <= 200_000 for card in turn.shown)
    assert all(value >= 16 for value in turn.spec("ram_gb"))


def test_the_cheapest_is_ranked_first_among_what_fits() -> None:
    rated = say("laptops")
    cheapest = say("laptops", "the cheapest one")
    prices = [card.price_cents for card in cheapest.shown]
    assert cheapest.category == "laptops"
    assert prices == sorted(prices)
    assert prices[0] < rated.shown[0].price_cents


@pytest.mark.parametrize(
    "message",
    ["no, show me Vexel laptops", "why not a Vexel laptop?", "why not Vexel laptops",
     "no problem, a Vexel laptop", "why don't you show me Vexel laptops"],
)  # fmt: skip
def test_a_brand_is_not_ruled_out_by_a_negation_that_is_not_about_it(message: str) -> None:
    turn = say(LAPTOPS, message)
    assert turn.state["exclude_brands"] == []
    assert brands_of(turn) == {"Vexel"}


@pytest.mark.parametrize(
    "message",
    ["no Vexel", "not Vexel, please", "nothing from Vexel", "anything but Vexel",
     "I don't want a Vexel", "not Quillon, Vexel or Nordlys"],
)  # fmt: skip
def test_real_negations_still_rule_a_brand_out(message: str) -> None:
    turn = say(LAPTOPS, message)
    assert "vexel" in turn.state["exclude_brands"]
    assert turn.shown
    assert "Vexel" not in brands_of(turn)


@pytest.mark.parametrize("message", ["a Vexel laptop but not Vexel", "not Vexel, a Vexel laptop"])
def test_a_brand_wanted_and_ruled_out_in_one_message_gets_a_question(message: str) -> None:
    for turn in (say(message), say(LAPTOPS, message)):
        assert "brand" in (turn.question or "")
        assert turn.shown == []


@pytest.mark.parametrize(
    "message",
    ["not Vexel, a Quillon laptop", "no Vexel, show me Quillon", "not Vexel, I want Quillon"],
)
def test_a_correction_after_a_comma_is_not_ruled_out(message: str) -> None:
    turn = say(LAPTOPS, message)
    assert turn.state["exclude_brands"] == ["vexel"]
    assert turn.state["brands"] == ["quillon"]


def test_naming_a_brand_ends_its_earlier_exclusion() -> None:
    turn = say(LAPTOPS, "not Vexel", "ok, show me Vexel after all")
    assert turn.question is None
    assert brands_of(turn) == {"Vexel"}


def test_a_brand_name_is_not_read_as_a_processor_requirement() -> None:
    assert say("Vexel laptop").filters() == {}


@pytest.mark.parametrize("message", ["with 16 GB", "16 GB or more", "16 gigs would be nice"])
def test_a_size_without_a_noun_is_applied_where_the_category_makes_it_clear(message: str) -> None:
    turn = say(LAPTOPS, message)
    assert turn.filters() == {"ram_gb": (16, None, [])}
    assert turn.shown
    assert all(value >= 16 for value in turn.spec("ram_gb"))


@pytest.mark.parametrize(
    ("first", "message", "key", "size"),
    [("laptop", "with 512 GB", "storage_gb", 512), ("phone", "with 8GB", "ram_gb", 8),
     ("phone", "with 128 GB", "storage_gb", 128)],
)  # fmt: skip
def test_small_sizes_are_memory_and_large_ones_storage(
    first: str, message: str, key: str, size: int
) -> None:
    assert say(first, message).filters() == {key: (size, None, [])}


@pytest.mark.parametrize(
    ("messages", "named"),
    [((LAPTOPS, "and 4K"), "4k"), ((LAPTOPS, "with 96 GB"), "96gb"),
     (("headphones", "16 GB"), "16gb"), (("I want something with 16 GB",), "16gb"),
     ((LAPTOPS, "with 3000 nits"), "3000nits")],
)  # fmt: skip
def test_a_number_with_a_unit_that_was_not_applied_is_named(
    messages: tuple[str, ...], named: str
) -> None:
    turn = say(*messages)
    assert named in turn.notices
    assert named in " ".join(turn.state["unapplied"])


def test_alternative_sizes_filter_at_the_smaller_one() -> None:
    assert say("laptop", "16GB or 32GB RAM").filters() == {"ram_gb": (16, None, [])}
    assert say("laptop", "8 or 16 GB RAM").filters() == {"ram_gb": (8, None, [])}


@pytest.mark.parametrize(("message", "size"), [("15 inch laptop", 15), ("17 inch please", 17)])
def test_a_whole_inch_is_its_size_class(message: str, size: int) -> None:
    turn = say("laptop", message)
    assert turn.shown
    assert all(size <= value < size + 1 for value in turn.spec("screen_size_in"))


@pytest.mark.parametrize(
    ("message", "category"),
    [("more RAM for my laptop", "memory"), ("more storage for my laptop", "storage"),
     ("extra storage for my laptop under $200", "storage"),
     ("show me a 1TB SSD", "ssds"), ("what about a memory kit?", "memory")],
)  # fmt: skip
@pytest.mark.parametrize("before", [(), (LAPTOPS,)])
def test_a_component_request_returns_components(
    before: tuple[str, ...], message: str, category: str
) -> None:
    turn = say(*before, message)
    assert turn.category == category
    assert turn.shown
    assert not any("laptop" in card.category_slug for card in turn.shown)


@pytest.mark.parametrize(
    ("message", "key", "size"),
    [("RAM should be 16 GB minimum", "ram_gb", 16), ("RAM: 16GB", "ram_gb", 16),
     ("the RAM needs to be 16GB or more", "ram_gb", 16), ("storage of 1TB", "storage_gb", 1000),
     ("1TB SSD", "storage_gb", 1000), ("I need a 1TB SSD", "storage_gb", 1000)],
)  # fmt: skip
def test_a_part_being_specified_keeps_the_laptop(message: str, key: str, size: int) -> None:
    turn = say(LAPTOPS, message)
    assert turn.category == "laptops"
    assert turn.state["budget_cents"] == 150_000
    assert turn.filters() == {key: (size, None, [])}
    assert turn.shown
    assert all(value >= size for value in turn.spec(key))


@pytest.mark.parametrize("message", ["what about other brands?", "show me other brands too"])
def test_asking_for_other_brands_clears_the_brand_filter(message: str) -> None:
    turn = say("Vexel laptop under $2000", message)
    assert turn.state["brands"] == []
    assert len(brands_of(turn)) > 1
    assert turn.state["budget_cents"] == 200_000


def test_other_brands_keeps_the_brands_ruled_out() -> None:
    turn = say("laptop, no Vexel", "any other brands?")
    assert turn.state["exclude_brands"] == ["vexel"]


def test_a_brand_is_not_carried_to_an_unrelated_product_and_that_is_said() -> None:
    turn = say("Vexel laptop under $2000", "show me headphones")
    assert (turn.category, turn.state["brands"]) == ("headphones", [])
    assert turn.state["budget_cents"] == 200_000
    assert turn.shown
    assert "You asked for Vexel with a different kind of product" in turn.notices


@pytest.mark.parametrize("message", ["Vexel headphones", "headphones from the same brand"])
def test_a_brand_named_again_stays_on_the_new_product(message: str) -> None:
    turn = say("Vexel laptop", message)
    assert turn.state["brands"] == ["vexel"]
    assert "different kind of product" not in turn.notices


@pytest.mark.parametrize(
    "message", ["budget: 1500", "I have 1500 to spend", "laptop for 1500", "1500", "1,500"]
)
def test_a_budget_without_a_currency_mark_is_applied(message: str) -> None:
    turn = say("I need a laptop", message)
    assert (turn.category, turn.state["budget_cents"]) == ("laptops", 150_000)
    assert turn.shown
    assert all(card.price_cents <= 150_000 for card in turn.shown)


def test_a_bare_minimum_is_applied() -> None:
    turn = say("I need a laptop", "over 1000")
    assert turn.state["min_budget_cents"] == 100_000
    assert turn.shown
    assert all(card.price_cents >= 100_000 for card in turn.shown)


@pytest.mark.parametrize(
    "message",
    ["a laptop with a sharp picture", "a laptop that beats my old one",
     "laptop with an Intel processor", "laptop with AMD graphics"],
)  # fmt: skip
def test_everyday_words_and_component_makers_are_not_missing_brands(message: str) -> None:
    assert "I do not have the brand" not in say(message).notices


def test_a_component_maker_is_reported_as_a_requirement() -> None:
    assert "intel processor" in say("laptop with an Intel processor").notices


@pytest.mark.parametrize(
    "message",
    ["my name is Priya Raman and I want a laptop", "a laptop, I have dyslexia",
     "a laptop like www.example.com/deal/42", "a laptop for my daughter Emma",
     "a laptop, nothing fancy, after my first one had a fan problem"],
)  # fmt: skip
def test_the_note_does_not_repeat_names_health_words_addresses_or_noise(message: str) -> None:
    notices = say(message).notices.lower()
    for word in ("priya", "raman", "dyslexia", "example", "emma", "nothing", "fan", "problem"):
        assert word not in notices.replace("in this catalog", "")


@pytest.mark.parametrize(
    "message",
    ["a charger for my laptop", "for my laptop I need a charger", "my laptop needs a charger"],
)
def test_the_product_the_shopper_owns_is_not_the_one_asked_for(message: str) -> None:
    assert mock_rules.extract_facts(message)["category"] == "chargers"


@pytest.mark.parametrize(
    "message",
    ["my password is test-test-2031", "something for code 4417", "a laptop, my pin is 8841"],
)
def test_the_note_does_not_start_repeating_secrets(message: str) -> None:
    notices = say(message).notices
    assert not any(part in notices for part in ("2031", "4417", "8841"))
