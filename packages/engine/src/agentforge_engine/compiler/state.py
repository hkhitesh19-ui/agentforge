"""State and result types shared by the compiler and the runner."""

from __future__ import annotations

import operator
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, Literal, TypedDict

from agentforge_engine.events import EngineEvent
from agentforge_engine.llm.base import ChatMessage, LlmAdapter, TokenUsage

EventEmitter = Callable[[EngineEvent], Awaitable[None]]
CancelCheck = Callable[[], Awaitable[bool]]


@dataclass(frozen=True)
class NodeStep:
    """One node execution. Summaries are short status lines, never prompts."""

    node_id: str
    node_type: str
    status: Literal["ok", "error"]
    started_at: datetime
    duration_ms: int
    summary: str
    error_code: str | None = None


@dataclass(frozen=True)
class ToolCallRecord:
    """Tool activity without arguments or results, which may hold secrets."""

    tool_name: str
    status: Literal["ok", "error"]
    duration_ms: int


@dataclass(frozen=True)
class RunLimits:
    max_steps: int
    timeout_seconds: float
    max_iterations: int | None


@dataclass
class RunContext:
    """Per-run mutable bookkeeping.

    Kept outside LangGraph channels so a failure still leaves the steps and tool
    calls collected so far, which the API can report.
    """

    limits: RunLimits
    started_at: float = field(default_factory=time.monotonic)
    steps: list[NodeStep] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    usages: list[TokenUsage | None] = field(default_factory=list)
    visits: dict[str, int] = field(default_factory=dict)
    on_event: EventEmitter | None = None
    should_cancel: CancelCheck | None = None
    approvals: frozenset[str] = frozenset()

    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def total_visits(self) -> int:
        return sum(self.visits.values())


@dataclass(frozen=True)
class CompiledPlan:
    node_ids: tuple[str, ...]
    node_types: dict[str, str]
    loop_targets: frozenset[str]
    max_steps: int
    timeout_seconds: float
    max_iterations: int | None


class WorkflowState(TypedDict, total=False):
    input: dict[str, Any]
    messages: Annotated[list[ChatMessage], operator.add]
    output: dict[str, Any]
    final_output: Any
    route: dict[str, str]
    context: RunContext
    adapter: LlmAdapter
