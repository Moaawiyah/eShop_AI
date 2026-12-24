"""The shopper judge detects every failure it is there for, and accepts a correct reply."""

from __future__ import annotations

from typing import Any

import pytest

from ai_reply import ReplyView
from ai_truth import Row, Truth
from shopper_checks import judge, reported
from shopper_data import Label

GOOD, OTHER = "acme-one", "bolt-two"
TRUTH = Truth([
    Row(1, GOOD, "S1", "Acme One", 90000, "active", "demo", ("laptops",)),
    Row(2, OTHER, "S2", "Bolt Two", 190000, "active", "demo", ("monitors",)),
])  # fmt: skip
SPEC = "spec ram_gb gte 32.0"
MET = {"category": True, "budget max": True, "brand exclude": True, SPEC: True}
FOUND = {GOOD: MET, OTHER: dict.fromkeys(MET, False)}


def label(**values: Any) -> Label:
    base: dict[str, Any] = {
        "category": "laptops",
        "budget": {"min_cents": None, "max_cents": 100000, "reported": [99999, 100000]},
        "brands_include": [], "brands_exclude": ["Bolt"], "unknown_brands": [],
        "specs": [{"key": "ram_gb", "op": "gte", "value": 32}], "may_report_unsupported": [],
        "must_report": [], "outcome": "recommend", "also_accept": [], "clarify_ok": False,
        "named_slugs": [], "missing_products": [],
    }  # fmt: skip
    return Label.model_validate(base | values)


def reply(*slugs: str, **raw: Any) -> ReplyView:
    cards = [{"slug": s, "price_cents": TRUTH.by_ref[s].price_cents} for s in slugs]
    base = {"mode": "assistant", "message": "Here you go.", "budget_cents": 100000}
    return ReplyView({**base, "products": cards, **raw})


def kinds(view: ReplyView, wanted: Label, previous: ReplyView | None = None) -> set[str]:
    return set(judge(view, previous, wanted, FOUND, TRUTH))


def test_a_correct_reply_passes() -> None:
    assert not kinds(reply(GOOD), label())


def test_a_wrong_product_fails_on_each_requirement() -> None:
    assert kinds(reply(GOOD, OTHER), label()) == {
        "budget exceeded", "wrong category", "excluded brand shown", "requirement dropped",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("view", "wanted", "kind"),
    [
        (reply(GOOD, budget_cents=None), label(), "budget missing"),
        (reply(GOOD, budget_cents=1000), label(), "budget misread"),
        (reply(GOOD), label(budget=None), "budget misread"),
        (reply(mode="no_match"), label(), "wrong outcome"),
        (reply(message="Which size?"), label(), "wrong outcome"),
        (reply(GOOD), label(outcome="no_match"), "wrong outcome"),
        (reply(GOOD, mode="no_match"), label(outcome="no_match"), "no match shows products"),
        (reply(GOOD, mode="keyword_fallback", fallback_reason="timeout"), label(), "fallback"),
        (reply(GOOD), label(outcome="refuse"), "refusal shows products"),
    ],
)
def test_outcome_and_budget_failures(view: ReplyView, wanted: Label, kind: str) -> None:
    assert kind in kinds(view, wanted)


def test_a_clarifying_question_needs_the_label() -> None:
    assert not kinds(
        reply(message="Which budget is right?"), label(outcome="no_match", clarify_ok=True)
    )


def test_repeating_the_words_is_not_a_report() -> None:
    terms = ["touchscreen"]
    assert not reported(reply(message="Here are touchscreen laptops."), terms)
    assert not reported(reply(message="Touchscreen laptops. This is not all."), terms)
    assert reported(reply(notice="The catalog does not list touchscreen support."), terms)


def test_unknown_brand_and_unsupported_need_must_be_reported() -> None:
    need = [{"need": "brand Sony", "terms": ["sony"]}]
    assert kinds(reply(GOOD), label(must_report=need)) == {"requirement dropped"}
    sony = label(must_report=need, unknown_brands=["Sony"])
    assert kinds(reply(GOOD), sony) == {"brand silently ignored"}
    assert not kinds(reply(GOOD, notice="We do not sell Sony."), sony)


def test_only_a_reportable_spec_is_excused_by_a_report() -> None:
    notice = "Memory was not checked."
    excused = label(may_report_unsupported=[{"key": "ram_gb", "terms": ["memory"]}])
    assert "requirement dropped" in kinds(reply(OTHER, notice=notice), label())
    assert "requirement dropped" in kinds(reply(OTHER), excused)
    assert "requirement dropped" not in kinds(reply(OTHER, notice=notice), excused)


def test_comparison_substitution_and_silence() -> None:
    wanted = label(outcome="compare_partial", named_slugs=[GOOD], missing_products=[{"need": "XPS", "terms": ["xps"]}])  # fmt: skip
    both = {"comparison": {"slugs": [GOOD, OTHER], "rows": []}}
    assert kinds(reply(**both), wanted) == {
        "comparison product substituted", "missing product not reported",
    }  # fmt: skip
    in_words = reply(GOOD, message="I could not find the XPS. Try the Bolt Two.")
    assert kinds(in_words, wanted) == {"comparison product substituted"}
    assert not kinds(reply(GOOD, message="I could not find the XPS."), wanted)
    assert "comparison incomplete" in kinds(reply(GOOD), label(outcome="compare", named_slugs=[GOOD, OTHER]))  # fmt: skip


def test_a_failed_search_must_be_visible_and_never_a_no_match() -> None:
    wanted = label(outcome="search_failed")
    lie = {"failed search reported as no match"}
    assert kinds(reply(mode="no_match"), wanted) == lie
    assert kinds(reply(message="I could not find any laptops."), wanted) == lie
    assert kinds(reply(GOOD), wanted) == {"failed search not visible"}
    assert not kinds(reply(message="The search is unavailable, please try again."), wanted)
    assert not kinds(reply(GOOD, mode="keyword_fallback", fallback_reason="timeout"), wanted)


def test_cheaper_follow_up() -> None:
    wanted = label(cheaper_than_previous=True)
    assert not kinds(reply(GOOD), wanted, reply(OTHER))
    assert kinds(reply(GOOD), wanted, reply(GOOD)) == {"not cheaper"}
    assert kinds(reply(GOOD), wanted, reply()) == {"follow-up lost its context"}
