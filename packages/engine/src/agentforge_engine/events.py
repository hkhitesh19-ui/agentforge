"""Engine events and secret redaction.

Events describe progress, not reasoning: node transitions, text deltas, tool
activity. Prompts, tool arguments and tool results are never part of an event.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

EngineEventType = Literal["node_start", "node_end", "token", "tool_call", "tool_result"]


@dataclass(frozen=True)
class EngineEvent:
    type: EngineEventType
    node_id: str | None = None
    node_type: str | None = None
    delta: str | None = None
    tool_name: str | None = None
    status: str | None = None
    duration_ms: int | None = None
    summary: str | None = None
    error_code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Wire format: camelCase, matching every other API payload."""
        fields = {
            "nodeId": self.node_id,
            "nodeType": self.node_type,
            "delta": self.delta,
            "toolName": self.tool_name,
            "status": self.status,
            "durationMs": self.duration_ms,
            "summary": self.summary,
            "errorCode": self.error_code,
        }
        payload: dict[str, Any] = {"type": self.type}
        payload.update({key: value for key, value in fields.items() if value is not None})
        return payload


_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*[^\s,;]+"),
    re.compile(r"(?i)(postgres(?:ql)?|rediss?)://[^:\s/]+:[^@\s]+@"),
)


def redact_text(text: str) -> str:
    """Mask credential-shaped substrings before a message leaves the engine."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[redacted]", redacted)
    return redacted
