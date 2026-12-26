"""Shopper requirements as attribute filters, grounded in the shopper's own words.

The model may propose attribute constraints, but a constraint is applied only when the shopper's
text supports it (ADR-0022: the model cannot invent a requirement). Support is derived from the
category's own schema and values: a yes/no attribute by its name or a synonym ("5G", "wired"),
a text attribute by one of its values ("linear", "DDR5", "4K"), a numeric attribute by a number
next to a compatible unit or noun ("27 inch", "144 Hz", "3 ports"). Constraints derived this way
are applied even when the model proposed nothing. Whatever cannot be applied is reported, by a
fixed template, so the reply never claims a full match it did not make.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.modules.ai import spec_numbers, spec_words
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.spec_words import find, normalize

__all__ = ["AttributeInfo", "Resolved", "derive", "holds", "notice_for", "resolve", "supported"]

# Requirement words we recognise even when the category has no such attribute (reported then).
KNOWN_TERMS: dict[str, str] = {
    "5g": "5G",
    "wireless": "wireless",
    "bluetooth": "Bluetooth",
    "noise cancelling": "noise cancelling",
    "noise canceling": "noise cancelling",
    "waterproof": "waterproof",
    "stylus": "stylus",
    "cellular": "cellular",
    "oled": "OLED",
}
MAX_APPLIED = 3  # the search tool takes three attribute filters; the rest is reported
MAX_LABEL = 40


@dataclass(frozen=True, slots=True)
class Resolved:
    applied: list[AttributeConstraint] = field(default_factory=list)  # all, also for follow-ups
    post: list[AttributeConstraint] = field(
        default_factory=list
    )  # the part the catalog cannot filter
    unapplied: list[str] = field(default_factory=list)  # fixed vocabularies and catalog names
    conflicts: list[str] = field(default_factory=list)  # attributes asked for two ways
    spans: tuple[tuple[int, int], ...] = ()  # the text understood, for the "left over" report


@dataclass(frozen=True, slots=True)
class Reading:
    constraints: dict[str, AttributeConstraint]
    conflicts: list[str]
    spans: list[tuple[int, int]]


def read(text: str, schema: Sequence[AttributeInfo]) -> Reading:
    """Every constraint the text itself states for this category's attributes."""
    normal = normalize(text)
    constraints: dict[str, AttributeConstraint] = {}
    conflicts: list[str] = []
    spans: list[tuple[int, int]] = []
    for info in schema:
        if info.data_type == "numeric":
            found = spec_numbers.bounds(info, normal, schema)
            if not found:
                continue
            low = max((b.minimum for b in found if b.minimum is not None), default=None)
            high = min((b.maximum for b in found if b.maximum is not None), default=None)
            spans += [b.span for b in found]
            if low is not None and high is not None and low > high:
                conflicts.append(info.name)
                continue
            sizes = list(dict.fromkeys(f"{s:g}" for b in found for s in b.sizes))[:5]
            constraints[info.key] = AttributeConstraint(
                key=info.key, minimum=low, maximum=high, values=sizes
            )
            continue
        reader = spec_words.booleans if info.data_type == "boolean" else spec_words.choices
        choices = reader(info, normal)
        if not choices:
            continue
        spans += [c.span for c in choices]
        values = {c.values for c in choices}
        if len(values) > 1 or not choices[0].values:
            conflicts.append(info.name)
        else:
            constraints[info.key] = AttributeConstraint(
                key=info.key, values=list(choices[0].values)
            )
    return Reading(constraints, conflicts, spans)


def derive(text: str, schema: Sequence[AttributeInfo]) -> list[AttributeConstraint]:
    return list(read(text, schema).constraints.values())


def supported(constraint: AttributeConstraint, text: str, schema: Sequence[AttributeInfo]) -> bool:
    """Does the shopper's text back a model-proposed constraint? Booleans need the attribute's
    name or a synonym; numbers need a typed number with a compatible unit equal to a bound;
    text attributes need every proposed value in the text."""
    info = next((a for a in schema if a.key == constraint.key), None)
    if info is None:
        return False
    normal = normalize(text)
    if info.data_type == "boolean":
        return bool(spec_words.booleans(info, normal))
    if info.data_type == "numeric":
        bounds = {b for b in (constraint.minimum, constraint.maximum) if b is not None}
        typed = {
            v
            for b in spec_numbers.bounds(info, normal, schema)
            for v in (b.minimum, b.maximum)
            if v is not None
        }
        return bool(bounds) and bounds <= typed
    return bool(constraint.values) and all(
        find(normalize(value), normal) for value in constraint.values
    )


def _role_key(key: str, schema: dict[str, AttributeInfo]) -> str:
    """RAM and storage sizes of a category that calls them differently (memory kits, drives,
    graphics cards)."""
    if key in schema:
        return key
    memory_kit = "ddr_generation" in schema
    if key == "ram_gb":
        other = "capacity_gb" if memory_kit else "memory_gb"
    elif key == "storage_gb" and not memory_kit:
        other = "capacity_gb"
    else:
        return key
    return other if other in schema else key


def _label(info: AttributeInfo | None) -> str:
    return (info.name if info else "an unrecognised requirement")[:MAX_LABEL]


def resolve(
    text: str,
    schema: Sequence[AttributeInfo],
    *,
    trusted: Iterable[AttributeConstraint],
    proposed: Iterable[AttributeConstraint],
    trusted_labels: dict[str, str] | None = None,
) -> Resolved:
    """The constraints to apply and the requirements that could not be applied.

    `trusted` are the shopper's explicit RAM or storage sizes and the previous turn's filters;
    `proposed` come from the model and need support. Everything is checked against `schema`."""
    by_key = {a.key: a for a in schema}
    applied: dict[str, AttributeConstraint] = {}
    unapplied: list[str] = []
    said = read(text, schema)
    for constraint in trusted:
        key = _role_key(constraint.key, by_key)
        if key in by_key:
            applied[key] = constraint.model_copy(update={"key": key})
        else:
            fallback = constraint.key.removesuffix("_gb").replace("_", " ")
            unapplied.append((trusted_labels or {}).get(constraint.key, fallback))
    for constraint in proposed:
        if constraint.key in applied or constraint.key in said.constraints:
            continue
        if supported(constraint, text, schema):
            applied[constraint.key] = constraint
        else:
            unapplied.append(_label(by_key.get(constraint.key)))
    applied.update(said.constraints)  # the shopper's own words win over any proposal
    normal = normalize(text)
    for term, label in KNOWN_TERMS.items():
        if find(term, normal) and not _covered(term, schema, applied):
            unapplied.append(label)
    chosen = list(applied.values())[:MAX_APPLIED]
    unapplied += [_label(by_key[c.key]) for c in list(applied.values())[MAX_APPLIED:]]
    post = [c for c in chosen if not by_key[c.key].filterable]
    return Resolved(
        applied=chosen,
        unapplied=list(dict.fromkeys(unapplied)),
        post=post,
        conflicts=said.conflicts,
        spans=tuple(said.spans),
    )


def _covered(
    term: str, schema: Sequence[AttributeInfo], applied: dict[str, AttributeConstraint]
) -> bool:
    for info in schema:
        if info.key in applied:
            values = [normalize(v) for v in applied[info.key].values]
            names = [normalize(info.name), *spec_words.BOOLEAN_SYNONYMS.get(info.key, ())]
            if any(term in p or p in term for p in [*names, *values]):
                return True
    return False


def holds(constraint: AttributeConstraint, value: bool | float | str | None) -> bool:
    """Does a product's spec value satisfy the constraint? A missing value never does."""
    if value is None:
        return False
    if isinstance(value, bool):
        return [str(value).lower()] == [v.lower() for v in constraint.values]
    if isinstance(value, int | float):
        if constraint.values:  # alternative sizes: inside one of their classes
            classes = (spec_numbers.size_class(float(v)) for v in constraint.values)
            return any(a <= value <= b for a, b in classes)
        low = constraint.minimum is None or value >= constraint.minimum
        high = constraint.maximum is None or value <= constraint.maximum
        return low and high
    return not constraint.values or value.lower() in {v.lower() for v in constraint.values}


def sizes_of(filters: Sequence[AttributeConstraint]) -> list[str]:
    """The alternative sizes asked for, in the order `alternatives` searches them."""
    listed = next((f for f in filters if f.minimum is not None and f.values), None)
    return list(listed.values) if listed else []


def alternatives(filters: Sequence[AttributeConstraint]) -> list[list[AttributeConstraint]]:
    """The catalog filters one range per attribute, so alternative sizes are one search each:
    the filter sets to search, their results taken together."""
    listed = next((f for f in filters if f.minimum is not None and f.values), None)
    if listed is None:
        return [list(filters)]
    others = [f for f in filters if f.key != listed.key]
    sets = []
    for size in listed.values:
        low, high = spec_numbers.size_class(float(size))
        one = AttributeConstraint(key=listed.key, minimum=low, maximum=high)
        sets.append([*others, one])
    return sets


def notice_for(unapplied: Sequence[str]) -> str | None:
    """A fixed sentence naming what was not applied. The words come from fixed vocabularies,
    catalog names, or are single plain words of the shopper (`leftovers`), never model text."""
    if not unapplied:
        return None
    more = " and more" if len(unapplied) > 8 else ""
    return "I could not apply these requirements: " + ", ".join(unapplied[:8]) + more + "."
