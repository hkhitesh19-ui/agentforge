"""Tool catalogue and safe test execution.

The test endpoint runs a tool with the same validation and protections the worker
uses. It is not an execution backdoor: SSRF checks, read-only SQL rules and
input validation all apply, and error messages are redacted.
"""

from __future__ import annotations

from agentforge_engine import ToolError, redact_text
from fastapi import APIRouter, HTTPException

from app.api.models import (
    ToolErrorResponse,
    ToolInfoResponse,
    ToolTestRequest,
    ToolTestResponse,
)
from app.services.tools import default_registry

router = APIRouter(prefix="/api/v1/tools", tags=["tools"])


@router.get("", response_model=list[ToolInfoResponse])
async def list_tools() -> list[ToolInfoResponse]:
    registry = default_registry()
    return [
        ToolInfoResponse(
            name=info.name,
            description=info.description,
            input_schema=info.input_schema,
            safety=info.safety,
            consequential=info.consequential,
        )
        for info in registry.describe()
    ]


@router.post("/{name}/test", response_model=ToolTestResponse)
async def test_tool(name: str, request: ToolTestRequest) -> ToolTestResponse:
    registry = default_registry()
    if not registry.has(name):
        raise HTTPException(
            status_code=404,
            detail={"code": "UNKNOWN_TOOL", "message": f"Unknown tool: {name}"},
        )
    if registry.require(name).consequential and not request.approved:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "APPROVAL_REQUIRED",
                "message": f"{name} performs a consequential action and needs approval",
            },
        )
    try:
        approved = frozenset({name}) if request.approved else frozenset()
        result = await registry.execute(name, request.input, approved=approved)
    except ToolError as exc:
        return ToolTestResponse(
            ok=False,
            error=ToolErrorResponse(code=exc.code, message=redact_text(str(exc))),
        )
    return ToolTestResponse(ok=True, result=result)
