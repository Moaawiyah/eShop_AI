"""The assistant HTTP contract the frontend builds against (SHOP-067)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.modules.ai.schemas import (
    AssistantComparison,
    AssistantMessageRequest,
    AssistantProduct,
    AssistantReply,
)


def reply(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "conversation_id": "abc12345", "mode": "assistant", "intent": "recommend",
        "message": "Hello", "products": [], "comparison": None, "notice": None,
        "fallback_reason": None, "budget_cents": None, "min_budget_cents": None, "suggestions": [],
    }  # fmt: skip
    return {**base, **overrides}


def product() -> AssistantProduct:
    return AssistantProduct(
        product_id=1, slug="a", name="A", brand="B", category_slug="c", price_cents=100,
        list_price_cents=None, availability="in_stock", image_url=None, rating_average=None,
        rating_count=0,
    )  # fmt: skip


def test_the_request_trims_whitespace_and_rejects_empty_or_extra_fields() -> None:
    assert AssistantMessageRequest(message="  hi  ").message == "hi"
    for bad in (
        {"message": "   "},
        {"message": ""},
        {"message": "x" * 20_001},
        {"message": "a", "x": 1},
    ):
        with pytest.raises(ValidationError):
            AssistantMessageRequest(**bad)  # type: ignore[arg-type]
    for bad_id in ("short", "has space in it", "x" * 65):
        with pytest.raises(ValidationError):
            AssistantMessageRequest(message="a", conversation_id=bad_id)


def test_reply_limits_follow_the_contract() -> None:
    assert AssistantReply(**reply(message="x" * 2000)).message  # type: ignore[arg-type]
    for bad in (
        {"message": "x" * 2001},
        {"products": [product()] * 7},
        {"suggestions": ["a"] * 5},
        {"mode": "other"},
        {"intent": "other"},
        {"fallback_reason": "other"},
    ):
        with pytest.raises(ValidationError):
            AssistantReply(**reply(**bad))  # type: ignore[arg-type]
    assert len(AssistantReply(**reply(products=[product()] * 6)).products) == 6  # type: ignore[arg-type]
    assert AssistantComparison(slugs=["a", "b"], rows=[]).slugs == ["a", "b"]


def test_product_cards_have_no_stock_count_field() -> None:
    assert set(AssistantProduct.model_fields) == {
        "product_id", "slug", "name", "brand", "category_slug", "price_cents", "list_price_cents",
        "availability", "image_url", "rating_average", "rating_count", "reason",
    }  # fmt: skip
    with pytest.raises(ValidationError):
        AssistantProduct(**{**product().model_dump(), "availability": "37"})


def test_the_routes_and_operation_ids_are_stable(make_settings) -> None:  # type: ignore[no-untyped-def]
    from app.main import create_app

    app: FastAPI = create_app(make_settings(app_env="test"))
    operations = {
        (path, method.upper()): operation["operationId"]
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/v1/assistant")
        for method, operation in item.items()
    }
    assert operations == {
        ("/api/v1/assistant/messages", "POST"): "assistant_send_message",
        ("/api/v1/assistant/messages/stream", "POST"): "assistant_stream_message",
        (
            "/api/v1/assistant/conversations/{conversation_id}",
            "DELETE",
        ): "assistant_reset_conversation",
    }
