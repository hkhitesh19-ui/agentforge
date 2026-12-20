"""Tool contract.

A tool declares its name, a description for the model, and a Pydantic model for
its arguments. The registry validates arguments before the handler runs, so a
model-generated tool call cannot smuggle unexpected fields into a handler.
"""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Tool(Protocol):
    name: str
    description: str
    safety: str
    consequential: bool
    args_model: type[BaseModel]

    async def run(self, arguments: BaseModel) -> dict[str, Any]: ...
