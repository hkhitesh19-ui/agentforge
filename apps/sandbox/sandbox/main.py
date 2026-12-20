"""HTTP surface for the sandbox.

Disabled unless `SANDBOX_ENABLED=true`, and every execution requires the shared
`SANDBOX_TOKEN`. The token is compared in constant time and never echoed.
"""

from __future__ import annotations

import os
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from sandbox.executor import execute_python

app = FastAPI(title="AgentForge sandbox", version="0.1.0")


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=4_000)
    timeoutSeconds: float = Field(default=5.0, ge=0.5, le=10.0)


class ExecuteResponse(BaseModel):
    stdout: str
    stderr: str
    exitCode: int
    timedOut: bool
    durationMs: int


def _require_enabled() -> None:
    if os.environ.get("SANDBOX_ENABLED", "false").lower() != "true":
        raise HTTPException(status_code=503, detail="Sandbox is disabled")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/execute", response_model=ExecuteResponse)
async def execute(
    request: ExecuteRequest,
    x_sandbox_token: str | None = Header(default=None),
) -> ExecuteResponse:
    _require_enabled()
    expected = os.environ.get("SANDBOX_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Sandbox token is not configured")
    if x_sandbox_token is None or not secrets.compare_digest(x_sandbox_token, expected):
        raise HTTPException(status_code=401, detail="Invalid sandbox token")

    result = await execute_python(request.code, timeout_seconds=request.timeoutSeconds)
    return ExecuteResponse(
        stdout=result.stdout,
        stderr=result.stderr,
        exitCode=result.exit_code,
        timedOut=result.timed_out,
        durationMs=result.duration_ms,
    )
