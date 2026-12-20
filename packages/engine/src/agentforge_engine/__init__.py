"""Shared execution engine for the API and the worker.

Contains the workflow compiler, LLM adapters, tool registry and the Redis-backed
run queue. It deliberately knows nothing about FastAPI or the HTTP layer.
"""

from agentforge_engine.compiler import (
    CompiledPlan,
    CompiledWorkflow,
    CompileError,
    ExecutionError,
    NodeStep,
    RunFailure,
    RunResult,
    ToolCallRecord,
    compile_workflow,
)
from agentforge_engine.evaluation import CheckResult, evaluate_case, output_text
from agentforge_engine.events import EngineEvent, redact_text
from agentforge_engine.history import parse_history, persist_run_history
from agentforge_engine.jobs import execute_run_job
from agentforge_engine.llm import (
    ChatMessage,
    LlmAdapter,
    LlmError,
    LlmResponse,
    MockLlm,
    ProviderNotConfigured,
    TokenUsage,
    ToolCall,
    ToolSpec,
    create_adapter,
)
from agentforge_engine.queue import RunPayload, RunStatus, RunStore
from agentforge_engine.templates import TEMPLATES, Template, template_by_id
from agentforge_engine.tools import (
    ToolError,
    ToolInfo,
    ToolRegistry,
    build_default_registry,
    build_demo_registry,
)

__all__ = [
    "ChatMessage",
    "CheckResult",
    "EngineEvent",
    "CompileError",
    "CompiledPlan",
    "CompiledWorkflow",
    "ExecutionError",
    "LlmAdapter",
    "LlmError",
    "LlmResponse",
    "MockLlm",
    "NodeStep",
    "ProviderNotConfigured",
    "RunPayload",
    "RunFailure",
    "RunResult",
    "RunStatus",
    "RunStore",
    "TokenUsage",
    "ToolCall",
    "ToolCallRecord",
    "ToolError",
    "ToolInfo",
    "TEMPLATES",
    "Template",
    "ToolRegistry",
    "ToolSpec",
    "build_default_registry",
    "build_demo_registry",
    "compile_workflow",
    "create_adapter",
    "evaluate_case",
    "execute_run_job",
    "output_text",
    "template_by_id",
    "parse_history",
    "persist_run_history",
    "redact_text",
]
