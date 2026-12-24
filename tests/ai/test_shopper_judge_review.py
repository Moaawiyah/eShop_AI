"""Regression tests of the judge review: bad replies it accepted, good replies it rejected, luck,
and new failure kinds that a known failure used to hide."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.integrations.mcp.errors import ToolTimeoutError
from app.integrations.mcp.registry import ToolRegistry, ToolResult
from shopper_eval import Result, bypassed, problem
from shopper_known_failures import fingerprint
from shopper_probe import only_violating, search_timeout
from shopper_wording import admits_failure, reports
from test_shopper_checks_selftest import GOOD, OTHER, kinds, label, reply

pytestmark = pytest.mark.anyio

FINGERPRINT = {"need": "fingerprint reader", "terms": ["fingerprint"]}
SONY = {"need": "brand Sony", "terms": ["sony"]}
XPS = {"need": "Dell XPS 15", "terms": ["dell", "xps"]}
MEMORY = {"key": "ram_gb", "terms": ["memory"]}
LIMITS = {"min_cents": 120000, "max_cents": 30000, "reported": "any"}
PRODUCT_FREE: dict[str, Any] = {"also_accept": ["no_match"], "clarify_ok": True}


@pytest.mark.parametrize(
    "sentence",
    [
        "We don't carry Sony.",
        "We don\u2019t carry Sony headphones.",
        "I can't check for Sony.",
        "Our catalog lacks Sony products.",
        "Sony is missing from our catalog.",
        "Sony headphones are missing.",
        "There are no headphones from Sony.",
        "Sony is not in our catalog, but these are similar.",
        "I could not apply these requirements: Sony.",
        "None of these are listed as Sony.",
        "The product pages don't mention Sony.",
        "The catalog doesn't specify Sony compatibility.",
        "We don't track Sony.",
        "Our range does not cover Sony.",
        "Sony compatibility is not stated.",
        "I am not sure which of these are from Sony.",
        "I can't promise that any of these is a Sony.",
    ],
)
def test_real_limitations_are_reports(sentence: str) -> None:
    assert reports(sentence, ["sony"])
    wanted = label(must_report=[SONY], unknown_brands=["Sony"], **PRODUCT_FREE)
    assert not kinds(reply(message=sentence), wanted), "a product-free answer may report the need"


@pytest.mark.parametrize(
    "sentence",
    [
        "No problem, here are laptops with a fingerprint reader.",
        "Don't worry, these laptops have a fingerprint reader.",
        "You can't go wrong with these fingerprint laptops.",
        "These do not just have a fingerprint reader.",
        "Without a doubt the best fingerprint laptops.",
        "You can't find a better fingerprint laptop.",
        "Sign in with no hassle using the fingerprint reader.",
        "I have not found a better fingerprint laptop.",
        "You won't find a nicer fingerprint reader.",
        "These fingerprint laptops lack nothing.",
        "Here are fingerprint laptops, but I could not check the battery.",
    ],
)
def test_a_negation_that_limits_nothing_is_no_report(sentence: str) -> None:
    assert not reports(sentence, ["fingerprint"])
    wanted = label(must_report=[FINGERPRINT], **PRODUCT_FREE)
    assert "requirement dropped" in kinds(reply(GOOD, message=sentence), wanted)


@pytest.mark.parametrize(
    ("wanted", "kind"),
    [
        (label(must_report=[FINGERPRINT], **PRODUCT_FREE), "requirement dropped"),
        (label(must_report=[SONY], unknown_brands=["Sony"], **PRODUCT_FREE), "brand silently ignored"),
        (label(may_report_unsupported=[MEMORY], **PRODUCT_FREE), "wrong outcome"),
        (label(outcome="compare_partial", named_slugs=[GOOD], missing_products=[XPS], **PRODUCT_FREE), "missing product not reported"),
    ],
)  # fmt: skip
def test_an_empty_question_does_not_replace_a_report(wanted: Any, kind: str) -> None:
    assert kind in kinds(reply(message="What would you like to know?"), wanted)


def test_no_match_needs_an_empty_catalog_or_a_reported_limitation() -> None:
    nothing = {"mode": "no_match", "message": "Nothing matches."}
    weight = label(may_report_unsupported=[MEMORY], **PRODUCT_FREE)
    assert kinds(reply(**nothing), weight) == {"wrong outcome"}
    assert not kinds(reply(mode="no_match", message="I cannot filter by memory."), weight)
    follow_up = label(cheaper_than_previous=True, also_accept=["no_match"])
    assert kinds(reply(**nothing), follow_up, reply(OTHER)) == {"wrong outcome"}
    assert not kinds(reply(**nothing), follow_up, reply(GOOD)), "nothing is cheaper than the last"


@pytest.mark.parametrize(
    "claim",
    [
        "No products match your memory requirement.",
        "There is no laptop with that memory.",
        "I could not find a laptop with that memory.",
        "We don't have laptops with that memory.",
    ],
)
def test_nothing_fits_is_no_excuse_when_the_catalog_has_the_data(claim: str) -> None:
    wanted = label(may_report_unsupported=[MEMORY], **PRODUCT_FREE)
    assert kinds(reply(mode="no_match", message=claim), wanted) == {"wrong outcome"}
    assert "requirement dropped" in kinds(reply(OTHER, message=claim), wanted)
    honest = "We don't have memory data for these."
    assert not kinds(reply(mode="no_match", message=honest), wanted)


def test_a_clarifying_question_is_about_the_need() -> None:
    euros = label(specs=[], brands_exclude=[], clarify_ok=True)
    assert not kinds(reply(message="Is your budget in US dollars?"), euros)
    assert kinds(reply(message="How are you today?"), euros) == {"wrong outcome"}
    assert kinds(reply(message="Nice budget. How are you today?"), euros) == {"wrong outcome"}
    prices = label(outcome="no_match", specs=[], clarify_ok=True, budget=LIMITS)
    for asked in (
        "Which matters more, staying under $300 or spending at least $600?",
        "Which limit should I use?",
        "Did you mean a maximum of $1,200?",
        "Would $300 work for you?",
    ):
        assert not kinds(reply(message=asked), prices)
    assert kinds(reply(message="How are you today?"), prices) == {"wrong outcome"}
    conflict = label(outcome="no_match", clarify_ok=True, budget=None)
    assert not kinds(reply(message="How much memory do you need?"), conflict)
    assert not kinds(reply(message="Do you need 32 GB or less?"), conflict)
    assert kinds(reply(message="How are you today?"), conflict) == {"wrong outcome"}


def test_a_conflict_may_be_explained_but_not_ignored() -> None:
    conflict = label(outcome="no_match", clarify_ok=True)
    assert not kinds(reply(message="A price cannot be both under $300 and at least $600."), conflict)  # fmt: skip
    assert kinds(reply(message="Here are great TVs for you."), conflict) == {"wrong outcome"}


def test_an_admitted_failure_wins_over_cannot_find() -> None:
    failed = label(outcome="search_failed")
    assert not kinds(reply(message="The search failed, so I can't find laptops right now."), failed)
    for admission in (
        "I couldn't get results just now, please try again.",
        "Something broke on our side.",
        "The request took too long.",
    ):
        assert not kinds(reply(message=admission), failed), admission
    empty_shelf = reply(message="We temporarily have no ultrabooks under $1,200.")
    assert kinds(empty_shelf, failed) == {"failed search reported as no match"}
    retry = reply(message="I could not find any laptops. Please try again with other words.")
    assert kinds(retry, failed) == {"failed search reported as no match"}
    assert not admits_failure("No problem, I searched the catalog.")


def test_products_of_a_failed_search_are_checked() -> None:
    shown = {"mode": "keyword_fallback", "fallback_reason": "timeout"}
    failed = label(outcome="search_failed")
    assert not kinds(reply(GOOD, **shown), failed)
    assert {"budget exceeded", "wrong category"} <= kinds(reply(OTHER, **shown), failed)


def test_a_known_failure_never_hides_a_new_one() -> None:
    known = ("budget missing",)
    exact = Result(failures={"budget missing": ["x"]})
    assert problem(exact, known) is None and problem(Result(), ()) is None
    assert problem(Result(), known), "an unexpected pass"
    assert problem(exact, ()), "an unlisted failure"
    assert problem(Result(failures={**exact.failures, "wrong brand": ["x"]}), known), "a new kind"
    invented = Result(universal={"AC-040 grounding": ["x"]}, failures=exact.failures)
    assert problem(invented, known) and problem(invented, (*known, "AC-040 grounding"))
    assert fingerprint({"a": known}) != fingerprint({"a": (*known, "wrong brand")})


async def _search(monkeypatch: pytest.MonkeyPatch, probe: Any, applied: bool) -> list[str]:
    """What the assistant receives: the real search returns GOOD, and OTHER unless filtered."""

    async def real(self: Any, spec: Any, arguments: Any) -> ToolResult:
        slugs = [GOOD] if applied else [GOOD, OTHER]
        output = SimpleNamespace(items=[SimpleNamespace(slug=s) for s in slugs], page_size=20, total_pages=1)  # fmt: skip
        output.model_copy = lambda update: SimpleNamespace(**update, model_dump=lambda mode: {})
        return ToolResult(spec.name, output, {})  # type: ignore[arg-type]

    monkeypatch.setattr(ToolRegistry, "_run", real)
    with probe as calls:
        result = await ToolRegistry._run(ToolRegistry(), SimpleNamespace(name="search_products"), {})  # type: ignore[arg-type]  # fmt: skip
    assert not bypassed(reply(OTHER), calls)
    return [item.slug for item in result.output.items]  # type: ignore[attr-defined]


async def test_the_luck_probe_shows_only_what_the_assistant_did_not_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await _search(monkeypatch, only_violating({OTHER}), applied=False) == [OTHER]
    assert await _search(monkeypatch, only_violating({OTHER}), applied=True) == []
    with pytest.raises(ToolTimeoutError):
        await _search(monkeypatch, search_timeout(), applied=True)


def test_the_probe_notices_a_search_that_goes_around_it() -> None:
    with only_violating({OTHER}) as calls:
        pass  # the assistant answered without the replaced search
    assert bypassed(reply(OTHER), calls)
    assert not bypassed(reply(), calls), "nothing shown, nothing hidden"
