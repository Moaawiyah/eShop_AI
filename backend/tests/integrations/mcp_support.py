"""A synthetic tool and registry for the generic MCP tests (no database, no model)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.mcp import Caller, Scope, ToolRegistry, ToolSpec

ASSISTANT = "test_assistant"


class EchoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=50)
    size: int = Field(default=1, ge=1, le=3)


class EchoOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=5000)
    availability: Literal["in_stock", "out_of_stock"] = "in_stock"


async def echo(args: EchoInput) -> EchoOutput:
    return EchoOutput(text=args.text * args.size)


async def boom(args: EchoInput) -> EchoOutput:
    raise RuntimeError("secret connection string postgresql://user:pw@host/db")


def spec(name: str = "echo_text", scope: Scope = Scope.PUBLIC, **extra: object) -> ToolSpec:
    return ToolSpec(
        name=name,
        description="Echo.",
        input_model=EchoInput,
        output_model=EchoOutput,
        handler=extra.pop("handler", echo),  # type: ignore[arg-type]
        required_scope=scope,
        **extra,  # type: ignore[arg-type]
    )


def registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(spec("echo_text"))
    reg.register(spec("staff_echo", Scope.STAFF))
    reg.register(spec("hidden_echo"))
    reg.allow(ASSISTANT, {"echo_text", "staff_echo"})
    return reg


ANON = Caller.anonymous()
