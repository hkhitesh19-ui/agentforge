"""Pydantic models for the AgentForge workflow contract.

This module mirrors `packages/shared-schema/src/workflow.ts` field for field.
Both sides are exercised by the same JSON fixtures in
`packages/shared-schema/fixtures`, so a drift shows up as a failing test on one
side rather than as a runtime surprise.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

WORKFLOW_SCHEMA_VERSION = "1"

NODE_TYPES = (
    "start",
    "llm",
    "tool",
    "condition",
    "memory",
    "human_approval",
    "sub_agent",
    "end",
)

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$"

TOOL_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$"

NodeId = Annotated[str, Field(pattern=ID_PATTERN)]
ToolName = Annotated[str, Field(pattern=TOOL_NAME_PATTERN, min_length=1, max_length=120)]


class ContractModel(BaseModel):
    """Base config: camelCase on the wire, snake_case in Python, no extras."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )


class Position(ContractModel):
    x: float
    y: float


class StartConfig(ContractModel):
    input_example: dict[str, Any] | None = None
    input_schema: dict[str, Any] | None = None


class LlmConfig(ContractModel):
    model: str | None = Field(default=None, min_length=1, max_length=120)
    system_prompt: str | None = Field(default=None, max_length=20_000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=100_000)
    tools: list[ToolName] | None = Field(default=None, max_length=50)
    pattern: Literal["react", "plan_execute"] = "react"


class ToolConfig(ContractModel):
    tool_name: ToolName
    arguments: dict[str, Any] | None = None


class ConditionConfig(ContractModel):
    expression: str = Field(min_length=1, max_length=2_000)


class MemoryConfig(ContractModel):
    strategy: Literal["session", "vector"] = "session"
    namespace: str | None = Field(default=None, min_length=1, max_length=120)


class HumanApprovalConfig(ContractModel):
    prompt: str = Field(min_length=1, max_length=2_000)
    timeout_ms: int | None = Field(default=None, ge=1_000, le=86_400_000)


class SubAgentConfig(ContractModel):
    workflow_id: NodeId | None = None
    instructions: str | None = Field(default=None, max_length=20_000)
    max_steps: int | None = Field(default=None, ge=1, le=100)
    tools: list[ToolName] | None = Field(default=None, max_length=50)


class EndConfig(ContractModel):
    output_key: str | None = Field(default=None, min_length=1, max_length=120)


class _NodeBase(ContractModel):
    id: NodeId
    label: str | None = Field(default=None, min_length=1, max_length=200)
    position: Position | None = None


class StartNode(_NodeBase):
    type: Literal["start"]
    config: StartConfig = Field(default_factory=StartConfig)


class LlmNode(_NodeBase):
    type: Literal["llm"]
    config: LlmConfig = Field(default_factory=LlmConfig)


class ToolNode(_NodeBase):
    type: Literal["tool"]
    config: ToolConfig


class ConditionNode(_NodeBase):
    type: Literal["condition"]
    config: ConditionConfig


class MemoryNode(_NodeBase):
    type: Literal["memory"]
    config: MemoryConfig = Field(default_factory=MemoryConfig)


class HumanApprovalNode(_NodeBase):
    type: Literal["human_approval"]
    config: HumanApprovalConfig


class SubAgentNode(_NodeBase):
    type: Literal["sub_agent"]
    config: SubAgentConfig = Field(default_factory=SubAgentConfig)


class EndNode(_NodeBase):
    type: Literal["end"]
    config: EndConfig = Field(default_factory=EndConfig)


WorkflowNode = Annotated[
    StartNode
    | LlmNode
    | ToolNode
    | ConditionNode
    | MemoryNode
    | HumanApprovalNode
    | SubAgentNode
    | EndNode,
    Field(discriminator="type"),
]


class WorkflowEdge(ContractModel):
    id: NodeId
    source: NodeId
    target: NodeId
    source_handle: str | None = Field(default=None, min_length=1, max_length=64)
    target_handle: str | None = Field(default=None, min_length=1, max_length=64)
    label: str | None = Field(default=None, min_length=1, max_length=200)
    is_loop: bool = False


class WorkflowSettings(ContractModel):
    max_steps: int = Field(default=20, ge=1, le=100)
    timeout_ms: int = Field(default=60_000, ge=1_000, le=600_000)
    max_iterations: int | None = Field(default=None, ge=1, le=50)


class WorkflowGraph(ContractModel):
    schema_version: Literal["1"]
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    nodes: list[WorkflowNode] = Field(min_length=1, max_length=200)
    edges: list[WorkflowEdge] = Field(default_factory=list, max_length=500)
    settings: WorkflowSettings = Field(default_factory=WorkflowSettings)
