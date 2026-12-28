"""The assistant graph (LangGraph core `StateGraph` only: no chat models, no checkpointer).

    guard -> (refuse | parse_intent -> route -> {search -> rank -> explain | clarify | compare |
              explain_spec | refuse}) -> no_match? -> validate_grounding -> compose

Bounded: the step count is capped by `recursion_limit`, the tool calls by the registry's
`TurnCounter`, every provider call by its timeout and token budget. The model never chooses a
tool or a product; it returns validated `Intent` and `Explanation` objects only. Nodes raise
`AssistantDegraded` to abandon the turn; the service answers with the keyword fallback.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.core.telemetry import tracing
from app.modules.ai import nodes_compare, nodes_ground, nodes_intent, nodes_search, nodes_text
from app.modules.ai.intent import IntentKind
from app.modules.ai.progress import NODE_STAGES
from app.modules.ai.turn import TurnDeps, TurnState

RECURSION_LIMIT = 25  # a normal turn visits at most nine nodes
Node = Callable[[TurnState, TurnDeps], Awaitable[TurnState]]
NODES: dict[str, Node] = {
    "guard": nodes_intent.guard,
    "parse_intent": nodes_intent.parse_intent,
    "search": nodes_search.search,
    "rank": nodes_search.rank_candidates,
    "explain": nodes_text.explain,
    "compare": nodes_compare.compare,
    "explain_spec": nodes_text.explain_spec,
    "refuse": nodes_text.refuse,
    "clarify": nodes_text.clarify,
    "no_match": nodes_text.no_match,
    "validate_grounding": nodes_ground.validate_grounding,
    "compose": nodes_ground.compose,
}
ROUTES = {
    IntentKind.RECOMMEND: "search",
    IntentKind.COMPARE: "compare",
    IntentKind.EXPLAIN_SPEC: "explain_spec",
    IntentKind.REFUSE: "refuse",
}


def bind(node: Node, deps: TurnDeps, name: str = "") -> Callable[[TurnState], Awaitable[TurnState]]:
    """The node as a one-argument coroutine over the graph state (dependencies injected).
    A streamed turn learns which stage the node belongs to (a fixed label, SHOP-071)."""
    stage = NODE_STAGES.get(name)

    async def run(state: TurnState) -> TurnState:
        if deps.progress is not None and stage is not None:
            deps.progress.enter(stage)
        with tracing.span("assistant step", step=name):
            return await node(state, deps)

    return run


async def route_node(_: TurnState) -> TurnState:
    return {}


def after_guard(state: TurnState) -> str:
    return "refuse" if state.get("refusal") else "parse_intent"


def after_parse(state: TurnState) -> str:
    return "refuse" if state.get("refusal") else ROUTES[state["kind"]]  # type: ignore[index]


def after_rank(state: TurnState) -> str:
    if state.get("question"):
        return "clarify"
    return "explain" if state.get("shown") else "no_match"


def after_compare(state: TurnState) -> str:
    return "validate_grounding" if state.get("comparison") is not None else "no_match"


def build_graph(deps: TurnDeps) -> CompiledStateGraph[TurnState, Any, TurnState, TurnState]:
    graph = StateGraph(TurnState)
    for name, node in NODES.items():
        graph.add_node(name, bind(node, deps, name))  # type: ignore[call-overload]
    graph.add_node("route", route_node)  # type: ignore[call-overload]
    graph.add_edge(START, "guard")
    graph.add_conditional_edges("guard", after_guard, ["refuse", "parse_intent"])
    graph.add_edge("parse_intent", "route")
    graph.add_conditional_edges("route", after_parse, list(ROUTES.values()))
    graph.add_edge("search", "rank")
    graph.add_conditional_edges("rank", after_rank, ["clarify", "explain", "no_match"])
    graph.add_edge("explain", "validate_grounding")
    graph.add_conditional_edges("compare", after_compare, ["validate_grounding", "no_match"])
    graph.add_edge("explain_spec", "validate_grounding")
    graph.add_edge("refuse", "validate_grounding")
    graph.add_edge("clarify", "validate_grounding")
    graph.add_edge("no_match", "validate_grounding")
    graph.add_edge("validate_grounding", "compose")
    graph.add_edge("compose", END)
    return graph.compile()


async def run_turn(deps: TurnDeps, state: TurnState) -> TurnState:
    result = await build_graph(deps).ainvoke(state, config={"recursion_limit": RECURSION_LIMIT})
    return cast(TurnState, result)
