"""Sandboxed Python execution.

The API and worker never run submitted code themselves. This tool forwards it to
a separate service that executes it in a constrained container. Configuration
comes from `SANDBOX_URL` and `SANDBOX_TOKEN`; without both, the tool refuses to
run instead of silently executing code somewhere else.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError

MAX_OUTPUT_CHARS = 16_000


class CodeExecuteArgs(ToolInput):
    code: str = Field(min_length=1, max_length=4_000)
    timeout_seconds: float = Field(default=5.0, ge=0.5, le=10.0)


class CodeExecuteTool:
    name = "code.execute"
    description = (
        "Run a short Python snippet in an isolated sandbox container and return its output. "
        "Use it for calculations or small data transformations, not for network or file access."
    )
    safety = (
        "Executes in a separate container with CPU, memory, file-size and output limits. "
        "The API process never runs submitted code. Requires explicit approval."
    )
    consequential = True
    args_model: type[BaseModel] = CodeExecuteArgs

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: Any) -> dict[str, Any]:
        base_url = os.environ.get("SANDBOX_URL", "").rstrip("/")
        token = os.environ.get("SANDBOX_TOKEN", "")
        if not base_url or not token:
            raise ToolError(
                "Sandbox is not configured (SANDBOX_URL and SANDBOX_TOKEN are required)",
                code="SANDBOX_UNAVAILABLE",
            )

        payload = {
            "code": arguments.code,
            "timeoutSeconds": arguments.timeout_seconds,
        }
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=httpx.Timeout(20.0),
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    "/execute", json=payload, headers={"X-Sandbox-Token": token}
                )
        except httpx.HTTPError as exc:
            raise ToolError(
                f"Sandbox request failed with {type(exc).__name__}", code="SANDBOX_ERROR"
            ) from exc

        if response.status_code == 401:
            raise ToolError("Sandbox rejected the configured token", code="SANDBOX_UNAUTHORIZED")
        if response.status_code >= 400:
            raise ToolError(f"Sandbox returned HTTP {response.status_code}", code="SANDBOX_ERROR")

        try:
            body = response.json()
            result = {
                "stdout": str(body["stdout"])[:MAX_OUTPUT_CHARS],
                "stderr": str(body["stderr"])[:MAX_OUTPUT_CHARS],
                "exitCode": int(body["exitCode"]),
                "timedOut": bool(body["timedOut"]),
                "durationMs": int(body["durationMs"]),
            }
        except (ValueError, KeyError, TypeError) as exc:
            raise ToolError("Sandbox returned an invalid response", code="SANDBOX_ERROR") from exc
        return result
