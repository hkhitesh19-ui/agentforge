"""HTTP request/response models.

camelCase on the wire to match the TypeScript client, snake_case in Python.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ExecuteWorkflowRequest(ApiModel):
    graph: dict[str, Any]
    input: dict[str, Any] = Field(default_factory=dict)
    provider: Literal["mock", "openai", "anthropic"] = "mock"
    model: str | None = None


class NodeStepResponse(ApiModel):
    node_id: str
    node_type: str
    status: Literal["ok", "error"]
    started_at: datetime
    duration_ms: int
    summary: str
    error_code: str | None = None


class ToolCallResponse(ApiModel):
    tool_name: str
    status: Literal["ok", "error"]
    duration_ms: int


class UsageResponse(ApiModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class RunErrorResponse(ApiModel):
    code: str
    message: str
    node_id: str | None = None


class ExecuteWorkflowResponse(ApiModel):
    status: Literal["succeeded", "failed"]
    provider: str
    model: str
    output: Any = None
    steps: list[NodeStepResponse]
    tool_calls: list[ToolCallResponse]
    usage: UsageResponse | None = None
    error: RunErrorResponse | None = None


class StartRunRequest(ApiModel):
    graph: dict[str, Any] | None = None
    workflow_id: str | None = Field(default=None, max_length=64)
    version_id: str | None = Field(default=None, max_length=64)
    input: dict[str, Any] = Field(default_factory=dict)
    provider: Literal["mock", "openai", "anthropic"] = "mock"
    model: str | None = None
    session_id: str | None = Field(default=None, max_length=64)
    approvals: list[str] = Field(default_factory=list, max_length=20)


class StartRunResponse(ApiModel):
    run_id: str
    status: str
    events_url: str


class RunStatusResponse(ApiModel):
    run_id: str
    status: str
    provider: str | None = None
    model: str | None = None
    workflow_id: str | None = None
    version_id: str | None = None
    output: Any = None
    usage: Any = None
    error: Any = None
    created_at: str | None = None
    updated_at: str | None = None


class CancelRunResponse(ApiModel):
    run_id: str
    status: str


class ToolInfoResponse(ApiModel):
    name: str
    description: str
    input_schema: dict[str, Any]
    safety: str
    consequential: bool


class ToolTestRequest(ApiModel):
    input: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False


class ToolErrorResponse(ApiModel):
    code: str
    message: str


class ToolTestResponse(ApiModel):
    ok: bool
    result: dict[str, Any] | None = None
    error: ToolErrorResponse | None = None


class SessionCreateRequest(ApiModel):
    title: str = Field(default="Untitled session", min_length=1, max_length=200)


class SessionMessage(ApiModel):
    role: Literal["user", "assistant"]
    content: str
    run_id: str | None = None
    at: str | None = None


class SessionSummary(ApiModel):
    id: str
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class SessionDetail(SessionSummary):
    messages: list[SessionMessage]


class DocumentCreateRequest(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=100_000)


class DocumentSummary(ApiModel):
    id: str
    title: str
    chunk_count: int
    created_at: datetime


class DocumentSearchRequest(ApiModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)


class DocumentSearchHit(ApiModel):
    chunk_id: str
    document_id: str
    title: str
    chunk_index: int
    content: str
    score: float


class DocumentSearchResponse(ApiModel):
    query: str
    results: list[DocumentSearchHit]


class WorkflowCreateRequest(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    graph: dict[str, Any]


class WorkflowUpdateRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    graph: dict[str, Any] | None = None


class WorkflowVersionSummary(ApiModel):
    version: int
    created_at: datetime
    node_count: int


class WorkflowSummary(ApiModel):
    id: str
    name: str
    published_version: int | None
    version_count: int
    updated_at: datetime


class WorkflowDetail(ApiModel):
    id: str
    name: str
    graph: dict[str, Any]
    published_version: int | None
    versions: list[WorkflowVersionSummary]
    updated_at: datetime


class WorkflowVersionDetail(WorkflowVersionSummary):
    graph: dict[str, Any]


class PublishResponse(ApiModel):
    version: int
    created: bool
    published_version: int


class RollbackRequest(ApiModel):
    version: int = Field(ge=1)


class NodeChange(ApiModel):
    id: str
    fields: list[str]


class SettingChange(ApiModel):
    key: str
    before: Any = None
    after: Any = None


class GraphDiff(ApiModel):
    from_version: int
    to_version: int
    nodes_added: list[str]
    nodes_removed: list[str]
    nodes_changed: list[NodeChange]
    edges_added: list[str]
    edges_removed: list[str]
    settings_changed: list[SettingChange]


class ApiKeyCreateRequest(ApiModel):
    name: str = Field(min_length=1, max_length=100)


class ApiKeyCreated(ApiModel):
    id: str
    name: str
    prefix: str
    key: str
    created_at: datetime


class ApiKeySummary(ApiModel):
    id: str
    name: str
    prefix: str
    created_at: datetime
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None


class PublicRunRequest(ApiModel):
    workflow_id: str
    input: dict[str, Any] = Field(default_factory=dict)


class RunHistorySummary(ApiModel):
    run_id: str
    status: str
    provider: str | None = None
    model: str | None = None
    workflow_id: str | None = None
    version_id: str | None = None
    duration_ms: int | None = None
    usage_available: bool = False
    total_tokens: int | None = None
    cost_usd: float | None = None
    cost_status: Literal["unavailable"] = "unavailable"
    created_at: datetime
    finished_at: datetime | None = None


class RunStepHistory(ApiModel):
    seq: int
    node_id: str
    node_type: str
    status: str
    started_at: datetime | None = None
    duration_ms: int
    summary: str
    error_code: str | None = None


class RunToolCallHistory(ApiModel):
    seq: int
    tool_name: str
    status: str
    duration_ms: int


class RunEventHistory(ApiModel):
    seq: int
    type: str
    at: datetime | None = None
    payload: dict[str, Any]


class RunTraceResponse(ApiModel):
    run: RunHistorySummary
    input: dict[str, Any]
    output: Any = None
    error: Any = None
    steps: list[RunStepHistory]
    tool_calls: list[RunToolCallHistory]
    events: list[RunEventHistory]


class EvaluationCaseInput(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    input: dict[str, Any] = Field(default_factory=dict)
    expected: dict[str, Any] = Field(default_factory=dict)


class CreateDatasetRequest(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    cases: list[EvaluationCaseInput] = Field(min_length=1, max_length=25)


class DatasetSummary(ApiModel):
    id: str
    workflow_id: str
    name: str
    case_count: int
    created_at: datetime


class EvaluationCaseResponse(ApiModel):
    id: str
    name: str
    input: dict[str, Any]
    expected: dict[str, Any]


class DatasetDetail(DatasetSummary):
    cases: list[EvaluationCaseResponse]


class EvaluationCheckResponse(ApiModel):
    name: str
    passed: bool
    detail: str
    skipped: bool = False


class EvaluationCaseResultResponse(ApiModel):
    case_id: str
    case_name: str
    status: str
    score: float
    checks: list[EvaluationCheckResponse]
    output: Any = None
    error: dict[str, Any] | None = None
    duration_ms: int
    answer_preview: str | None = None


class EvaluationRunSummary(ApiModel):
    id: str
    dataset_id: str
    workflow_id: str
    version_id: str | None = None
    version_number: int | None = None
    provider: str
    status: str
    summary: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None = None


class EvaluationRunDetail(EvaluationRunSummary):
    results: list[EvaluationCaseResultResponse]


class StartEvaluationRequest(ApiModel):
    version_id: str | None = Field(default=None, max_length=64)
    provider: Literal["mock", "openai", "anthropic"] = "mock"


class CompareCaseResponse(ApiModel):
    case_id: str
    case_name: str
    left_status: str
    left_score: float
    right_status: str
    right_score: float


class CompareEvaluationsResponse(ApiModel):
    left: EvaluationRunSummary
    right: EvaluationRunSummary
    score_delta: float
    cases: list[CompareCaseResponse]


class TemplateResponse(ApiModel):
    id: str
    title: str
    use_case: str
    summary: str
    status: str
    requirements: list[str]
    approvals: list[str]
    graph: dict[str, Any]


class ImportTemplateRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)


class ImportTemplateResponse(ApiModel):
    id: str
    name: str
    graph: dict[str, Any]
