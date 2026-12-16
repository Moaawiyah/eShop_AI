"""The graph's shape: bounded, explicit nodes, no checkpointer, no chat models."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

from app.modules.ai.graph import NODES, RECURSION_LIMIT, ROUTES, build_graph
from app.modules.ai.turn import TurnDeps


def deps() -> TurnDeps:
    return TurnDeps(
        tools=MagicMock(), llm=MagicMock(), reference=MagicMock(), canary="c", max_message_chars=1
    )


def test_the_graph_has_the_documented_nodes_and_edges() -> None:
    graph = build_graph(deps()).get_graph()
    assert {"guard", "parse_intent", "route", "search", "rank", "explain", "compare"} <= set(
        graph.nodes
    )
    assert {"explain_spec", "refuse", "no_match", "validate_grounding", "compose"} <= set(
        graph.nodes
    )
    edges = {(e.source, e.target) for e in graph.edges}
    assert ("__start__", "guard") in edges
    assert ("guard", "parse_intent") in edges
    assert ("guard", "refuse") in edges  # deterministic refusal skips the model
    assert ("validate_grounding", "compose") in edges
    assert ("compose", "__end__") in edges
    assert set(NODES) | {"route"} == set(graph.nodes) - {"__start__", "__end__"}
    assert set(ROUTES.values()) == {"search", "compare", "explain_spec", "refuse"}


def test_the_step_limit_is_bounded() -> None:
    assert RECURSION_LIMIT <= 25


def test_no_chat_model_integration_is_loaded() -> None:
    """`langchain_core` arrives with LangGraph core; chat-model packages must not."""
    build_graph(deps())
    forbidden = ("langchain_anthropic", "langchain_openai", "langchain_community", "langchain.")
    assert not any(name.startswith(forbidden) for name in sys.modules)
    assert "langchain" not in sys.modules
