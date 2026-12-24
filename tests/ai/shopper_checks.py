"""Judges one shopper reply against its frozen label. Pure functions, no app calls.

`judge` returns failure kind -> details. A requirement counts as reported only when one sentence
of the answer or its notice names it together with a limitation ("does not list", "no ... from",
"cannot check"): repeating the shopper's words is not a report.
"""

from __future__ import annotations

import re

from ai_reply import ReplyView
from ai_truth import Truth
from shopper_data import Label
from shopper_truth import Verdicts

Failures = dict[str, list[str]]

LIMITATION = re.compile(
    r"\b(no|not|none|nor|cannot|unable|unknown|unavailable|unsupported|without|ignored)\b"
    r"|n['\u2019]t\b",
    re.I,
)
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n+")
CLAIMS_NOTHING_FITS = re.compile(
    r"\bno\s+(?:\w+\s+){0,3}(?:match|matches|products?|results?|items?)\b|\bnothing\b"
    r"|(?:not|n['\u2019]t)\s+(?:find|have|carry|sell)\b|\bnone\b",
    re.I,
)
ADMITS_FAILURE = re.compile(
    r"problem|trouble|unavailable|try again|went wrong|failed|too long|temporar"
    r"|(?:not|n['\u2019]t)\s+(?:search|reach|complete|load)",
    re.I,
)
KIND_BY_REQUIREMENT = {
    "budget max": "budget exceeded",
    "budget min": "below the stated minimum",
    "category": "wrong category",
    "brand include": "wrong brand",
    "brand exclude": "excluded brand shown",
}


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
    words = re.compile("|".join(rf"\b{re.escape(term)}\b" for term in terms), re.I)
    return any(
        words.search(sentence) and LIMITATION.search(sentence)
        for sentence in SENTENCE_END.split(view.claim_text)
    )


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
    excused = {r.key for r in label.may_report_unsupported if reported(view, r.terms)}
    out: Failures = {}
    for slug in dict.fromkeys(view.refs):
        for name, met in found.get(slug, {}).items():
            if met or (name.startswith("spec ") and name.split()[1] in excused):
                continue
            kind = KIND_BY_REQUIREMENT.get(name, "requirement dropped")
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
    if view.mode == "no_match" or CLAIMS_NOTHING_FITS.search(view.claim_text):
        return {"failed search reported as no match": [f"mode {view.mode}"]}
    if view.get("fallback_reason") or ADMITS_FAILURE.search(view.claim_text):
        return {}
    return {"failed search not visible": [f"mode {view.mode}"]}


def cheaper(view: ReplyView, previous: ReplyView | None) -> Failures:
    before = [p["price_cents"] for p in previous.products] if previous else []
    if not before:
        return {"follow-up lost its context": ["the earlier turn showed no products"]}
    dear = [p["slug"] for p in view.products if p["price_cents"] >= max(before)]
    return {"not cheaper": dear} if dear else {}


def judge(
    view: ReplyView, previous: ReplyView | None, label: Label, found: Verdicts, truth: Truth
) -> Failures:
    got = outcome(view)
    if label.outcome == "search_failed":
        return {"http error": [str(view.status)]} if got == "http_error" else failed_search(view)
    if got == "fallback":
        return {"fallback": [str(view.get("fallback_reason"))]}
    out: Failures = {}
    if got not in accepted(label):
        out["wrong outcome"] = [f"got {got}, expected {label.outcome}"]
    if label.outcome == "refuse":
        return out | ({"refusal shows products": view.refs} if view.refs else {})
    if got == "clarify" and label.clarify_ok:
        return out
    if label.named_slugs or label.missing_products:
        return out | comparison(view, label, truth)
    if got == "no_match" and view.refs:
        out["no match shows products"] = view.refs
    if got == "recommend" or label.outcome == "no_match":
        out |= budget_field(view, label)
    out |= shown_products(view, label, found) | unreported(view, label)
    if label.cheaper_than_previous:
        out |= cheaper(view, previous)
    return out
