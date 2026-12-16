"""Provider-independent LLM access (ADR-0020, SHOP-065).

Consumers depend on `port.LlmPort` only. A provider (the deterministic mock by default, the
Gatekeeper-guarded Anthropic adapter when every enabling switch is set) implements the small
`port.LlmProvider` protocol; `gatekept.GatekeptLlm` adds budgets, timeouts, cancellation
safety and structured-output validation around ANY provider, so there is one choke point.

This package must not import `anthropic` (only `anthropic_adapter` does, lazily from the
registry) and never logs prompts, responses or keys.
"""
