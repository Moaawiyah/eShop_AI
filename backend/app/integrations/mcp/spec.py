"""Tool definition: typed, read-only, with the scope a caller needs."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from app.integrations.mcp.caller import Scope

NAME = re.compile(r"^[a-z]+(_[a-z]+){1,3}$")
# Defence in depth for ADR-0021: a name with a write, execution or privileged-data word cannot
# be registered, so a write tool cannot be added by accident.
FORBIDDEN_NAME_WORDS = frozenset(
    {
        "add",
        "admin",
        "approve",
        "buy",
        "cancel",
        "charge",
        "checkout",
        "clear",
        "create",
        "delete",
        "deploy",
        "destroy",
        "drop",
        "edit",
        "email",
        "exec",
        "execute",
        "file",
        "http",
        "insert",
        "ops",
        "order",
        "password",
        "pay",
        "payment",
        "post",
        "put",
        "refund",
        "remove",
        "reset",
        "restart",
        "run",
        "send",
        "set",
        "shell",
        "sql",
        "stock",
        "submit",
        "update",
        "upload",
        "write",
    }
)
MAX_DESCRIPTION = 400


@dataclass(frozen=True, slots=True)
class ToolSpec[I: BaseModel, O: BaseModel]:
    name: str
    description: str
    input_model: type[I]
    output_model: type[O]
    handler: Callable[[I], Awaitable[O]]
    required_scope: Scope = Scope.PUBLIC
    read_only: Literal[True] = True
    timeout_seconds: float = 5.0
    max_output_bytes: int = 60_000

    def __post_init__(self) -> None:
        if not NAME.fullmatch(self.name) or FORBIDDEN_NAME_WORDS & set(self.name.split("_")):
            raise ValueError(f"Tool name {self.name!r} is not allowed.")
        if not self.description or len(self.description) > MAX_DESCRIPTION:
            raise ValueError("A tool needs a short description.")
        if self.input_model.model_config.get("extra") != "forbid":
            raise ValueError("Tool input models must forbid extra fields.")
        if self.read_only is not True:
            raise ValueError("Only read-only tools exist (ADR-0021).")

    def json_schemas(self) -> tuple[dict[str, Any], dict[str, Any]]:
        return self.input_model.model_json_schema(), self.output_model.model_json_schema()
