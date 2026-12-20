"""Tool registry with argument validation and error normalisation.

P1 ships the seam and one deterministic demo tool. The real tool set (HTTP,
read-only SQL, sandboxed code, Slack, GitHub) and their protections arrive in
P4 and P8.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from agentforge_engine.llm.base import ToolSpec
from agentforge_engine.tools.base import Tool


class ToolError(Exception):
    def __init__(self, message: str, *, code: str = "TOOL_ERROR") -> None:
        super().__init__(message)
        self.code = code


class UnknownTool(ToolError):
    def __init__(self, name: str) -> None:
        super().__init__(f"Unknown tool: {name}", code="UNKNOWN_TOOL")
        self.name = name


class ToolInputError(ToolError):
    def __init__(self, name: str, details: str) -> None:
        super().__init__(f"Invalid input for tool {name}: {details}", code="TOOL_INPUT_INVALID")


class ApprovalRequired(ToolError):
    def __init__(self, name: str) -> None:
        super().__init__(
            f"Tool {name} requires explicit approval before it can run",
            code="APPROVAL_REQUIRED",
        )


class ToolExecutionError(ToolError):
    def __init__(self, name: str, error_type: str) -> None:
        super().__init__(f"Tool {name} failed with {error_type}", code="TOOL_ERROR")


@dataclass(frozen=True)
class ToolInfo:
    name: str
    description: str
    input_schema: dict[str, Any]
    safety: str
    consequential: bool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool {tool.name} is already registered")
        self._tools[tool.name] = tool

    def has(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def require(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownTool(name)
        return tool

    def spec(self, name: str) -> ToolSpec:
        tool = self.require(name)
        return ToolSpec(
            name=tool.name,
            description=tool.description,
            parameters=tool.args_model.model_json_schema(),
        )

    def specs(self, names: Sequence[str]) -> list[ToolSpec]:
        return [self.spec(name) for name in names]

    def describe(self) -> list[ToolInfo]:
        return [
            ToolInfo(
                name=tool.name,
                description=tool.description,
                input_schema=tool.args_model.model_json_schema(),
                safety=getattr(tool, "safety", "No special protections declared."),
                consequential=getattr(tool, "consequential", False),
            )
            for tool in sorted(self._tools.values(), key=lambda item: item.name)
        ]

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        approved: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        tool = self.require(name)
        if getattr(tool, "consequential", False) and name not in approved:
            raise ApprovalRequired(name)
        try:
            parsed = tool.args_model.model_validate(arguments)
        except ValidationError as exc:
            # Field locations and messages only - never echo the submitted values,
            # which could contain credentials.
            details = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'arguments'}: {error['msg']}"
                for error in exc.errors()[:3]
            )
            raise ToolInputError(name, details) from exc

        try:
            return await tool.run(parsed)
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalise tool failures for the run record
            raise ToolExecutionError(name, type(exc).__name__) from exc
