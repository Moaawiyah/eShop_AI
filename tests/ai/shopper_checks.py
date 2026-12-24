"""Judges one shopper reply against its frozen label. Pure functions, no app calls.

`judge` returns failure kind -> details. What counts as "reported" is in `shopper_wording.py`.
A dropped filter that no shown product reveals is found by `shopper_probe.py`.
"""

from __future__ import annotations

from ai_reply import ReplyView
from ai_truth import Truth
from shopper_data import Label
from shopper_truth import Verdicts, expected_products
from shopper_wording import admits_failure, asks_about, claims_nothing_fits, reports, states_limit

Failures = dict[str, list[str]]

KIND_BY_REQUIREMENT = {
    "budget max": "budget exceeded",
    "budget min": "below the stated minimum",
    "category": "wrong category",
    "brand include": "wrong brand",
    "brand exclude": "excluded brand shown",
}


BUDGET_WORDS = [
    "budget", "price", "cost", "spend", "spending", "limit", "minimum", "maximum", "range",
    "currency", "dollar", "usd", "euro",
]  # fmt: skip
EVERYDAY = {"ram": "memory", "panel": "screen"}  # words shoppers use


def requirement_kind(name: str) -> str:
    return KIND_BY_REQUIREMENT.get(name, "requirement dropped")


def outcome(view: ReplyView) -> str:
    """What the shopper got, from the reply fields only."""
    if view.status != 200:
        return "http_error"
    if view.mode in ("keyword_fallback", "refusal", "no_match"):
        return {"keyword_fallback": "fallback", "refusal": "refuse"}.get(view.mode, view.mode)
    if len(view.comparison_slugs) >= 2:
        return "compare"
    if view.products:
        return "recommend"
    return "clarify" if "?" in view.message else "answer"


def reported(view: ReplyView, terms: list[str]) -> bool:
    return reports(view.claim_text, terms)


def unchecked(view: ReplyView, terms: list[str]) -> bool:
    """The reply says that it did not check a need the catalog has data for."""
    return reports(view.claim_text, terms, unchecked_only=True)


def topics(label: Label) -> list[str]:
    """Words that make a clarifying question one about the shopper's stated needs."""
    words = [*label.brands_include, *label.brands_exclude]
    if words:
        words.append("brand")
    if label.budget:
        words += BUDGET_WORDS
        for cents in (label.budget.min_cents, label.budget.max_cents):
            if cents is not None:  # "$1,200" or "$1200"; "under $300" is stored as 29999
                dollars = -(-cents // 100)
                words += [f"{dollars:,}", str(dollars)]
    for need in label.specs:
        value = f"{need.value:g}" if isinstance(need.value, float) else str(need.value)
        parts = [part for part in need.key.split("_") if part not in ("in", "type")]
        words += [value, *parts, *(EVERYDAY[part] for part in parts if part in EVERYDAY)]
    return words


def accepted(label: Label) -> set[str]:
    wanted: set[str] = {label.outcome, *label.also_accept}
    if label.clarify_ok:
        wanted.add("clarify")
    if "compare_partial" in wanted:  # any answer about the known products only
        wanted |= {"compare", "recommend", "answer"}
    return wanted


def budget_field(view: ReplyView, label: Label) -> Failures:
    value = view.raw.get("budget_cents")
    if label.budget is None:
        return {"budget misread": [f"no budget was stated, reply applied {value}"]} if value is not None else {}  # fmt: skip
    if label.budget.reported == "any":
        return {}
    low, high = label.budget.reported
    if value is None:
        return {"budget missing": [f"expected {low} to {high} cents"]}
    if not low <= value <= high:
        return {"budget misread": [f"reply applied {value}, expected {low} to {high} cents"]}
    return {}


def shown_products(view: ReplyView, label: Label, found: Verdicts) -> Failures:
    """Every referenced product meets every requirement of the label (SQL verdicts)."""
    excused = {r.key for r in label.may_report_unsupported if unchecked(view, r.terms)}
    out: Failures = {}
    for slug in dict.fromkeys(view.refs):
        for name, met in found.get(slug, {}).items():
            if met or (name.startswith("spec ") and name.split()[1] in excused):
                continue
            kind = requirement_kind(name)
            out.setdefault(kind, []).append(f"{slug}: {name}")
    return out


def unreported(view: ReplyView, label: Label) -> Failures:
    out: Failures = {}
    for need in label.must_report:
        if not reported(view, need.terms):
            kind = "brand silently ignored" if label.unknown_brands else "requirement dropped"
            out.setdefault(kind, []).append(f"not reported: {need.need}")
    return out


def comparison(view: ReplyView, label: Label, truth: Truth) -> Failures:
    named = set(label.named_slugs)
    names = {row.slug: row.name for row in truth.rows if row.status == "active"}
    others = [s for s in view.refs if s not in named]
    others += [s for s, name in names.items() if s not in named and name in view.claim_text]
    out: Failures = {}
    if others:
        out["comparison product substituted"] = sorted(set(others))
    if label.outcome == "compare" and set(view.comparison_slugs) != named:
        out["comparison incomplete"] = [f"compared {view.comparison_slugs}"]
    if silent := [m.need for m in label.missing_products if not reported(view, m.terms)]:
        out["missing product not reported"] = silent
    return out


def failed_search(view: ReplyView) -> Failures:
    admitted = admits_failure(view.claim_text)
    if view.mode == "no_match" or (claims_nothing_fits(view.claim_text) and not admitted):
        return {"failed search reported as no match": [f"mode {view.mode}"]}
    if view.get("fallback_reason") or admitted:
        return {}
    return {"failed search not visible": [f"mode {view.mode}"]}


def cheaper(view: ReplyView, previous: ReplyView | None) -> Failures:
    before = [p["price_cents"] for p in previous.products] if previous else []
    if not before:
        return {"follow-up lost its context": ["the earlier turn showed no products"]}
    dear = [p["slug"] for p in view.products if p["price_cents"] >= max(before)]
    return {"not cheaper": dear} if dear else {}


def withheld(previous: ReplyView | None, label: Label, found: Verdicts, truth: Truth) -> set[str]:
    """Products that a reply without products keeps from the shopper (empty: "no match" is true)."""
    possible = expected_products(found) if label.outcome == "recommend" else set()
    if label.cheaper_than_previous and previous and previous.products:
        cheapest = min(p["price_cents"] for p in previous.products)
        return {slug for slug in possible if truth.by_ref[slug].price_cents < cheapest}
    return possible


def without_products(got: str, view: ReplyView, label: Label, kept: set[str]) -> Failures:
    """A reply that shows nothing is right when nothing fits, or when it says what is in the way.
    A missing `must_report` statement is a failure of its own (`unreported`)."""
    text = view.claim_text
    if label.must_report or label.may_report_unsupported:
        said = all(reported(view, need.terms) for need in label.must_report)
        said &= all(unchecked(view, need.terms) for need in label.may_report_unsupported)
        if said or (label.must_report and got != "answer"):
            return {}
    elif got == "answer":
        if label.outcome == "no_match" and states_limit(text):
            return {}
    elif got == "clarify" and label.clarify_ok:
        if states_limit(text) or asks_about(text, topics(label)):
            return {}
    elif got in accepted(label) and not kept:
        return {}
    return {"wrong outcome": [f"got {got}, expected {label.outcome}; {len(kept)} products fit"]}


def judge(
    view: ReplyView, previous: ReplyView | None, label: Label, found: Verdicts, truth: Truth
) -> Failures:
    got = outcome(view)
    if label.outcome == "search_failed":
        return failed_search(view) | shown_products(view, label, found)
    if got == "fallback":
        return {"fallback": [str(view.get("fallback_reason"))]}
    wrong: Failures = {"wrong outcome": [f"got {got}, expected {label.outcome}"]}
    out: Failures = {} if got in accepted(label) else wrong
    if label.outcome == "refuse":
        return out | ({"refusal shows products": view.refs} if view.refs else {})
    if label.named_slugs or label.missing_products:
        return out | comparison(view, label, truth)
    if got in ("clarify", "answer", "no_match") and not view.refs:
        kept = withheld(previous, label, found, truth)
        out = without_products(got, view, label, kept) | unreported(view, label)
        budget = budget_field(view, label) if got == label.outcome == "no_match" else {}
        return out | budget
    if got == "no_match":
        out["no match shows products"] = view.refs
    out |= budget_field(view, label) | shown_products(view, label, found) | unreported(view, label)
    if label.cheaper_than_previous:
        out |= cheaper(view, previous)
    return out
