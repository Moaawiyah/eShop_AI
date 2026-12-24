"""Merging the model's proposal with the shopper's words and the stored state."""

from __future__ import annotations

from app.modules.ai.budget import Budget
from app.modules.ai.intent import AttributeConstraint, Intent, IntentKind
from app.modules.ai.nodes_intent import merge_with_history
from app.modules.ai.state import Conversation, StoredIntent


def conversation(previous: StoredIntent | None = None) -> Conversation:
    return Conversation(created_at=0, touched_at=0, last_intent=previous)


def test_model_attribute_filters_need_a_basis_in_the_text_or_the_stored_intent() -> None:
    invented = [
        AttributeConstraint(key="ram_gb", minimum=64),
        AttributeConstraint(key="weight_kg", maximum=1),
    ]
    intent = Intent(kind=IntentKind.RECOMMEND, attributes=invented)
    merged = merge_with_history(intent, "a laptop", conversation())
    assert merged["attributes"] == []  # the shopper asked for neither
    said = merge_with_history(intent, "a laptop with 16 GB RAM", conversation())
    assert [(a.key, a.minimum) for a in said["attributes"]] == [("ram_gb", 16.0)]  # their number
    previous = StoredIntent(
        kind=IntentKind.RECOMMEND, attributes=[AttributeConstraint(key="weight_kg", maximum=2)]
    )
    follow = merge_with_history(intent, "cheaper please", conversation(previous))
    assert [a.key for a in follow["attributes"]] == ["weight_kg"]  # inherited, not the model's


def test_the_budget_hint_from_the_unredacted_text_wins() -> None:
    intent = Intent(kind=IntentKind.RECOMMEND)
    merged = merge_with_history(
        intent, "laptop under [phone]", conversation(), budget_hint=Budget(max_cents=90_000)
    )
    assert merged["budget_cents"] == 90_000
