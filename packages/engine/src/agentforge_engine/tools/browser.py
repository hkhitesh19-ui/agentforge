"""Playwright browser inspection tool forwarding requests to browser-sandbox."""

from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError


class BrowserInspectArgs(ToolInput):
    url: str = Field(min_length=8, max_length=2_000)
    timeout_seconds: float = Field(default=12.0, ge=2.0, le=25.0)


class BrowserInspectTool:
    name = "browser.inspect"
    description = (
        "Open a public web page in an isolated Playwright Chromium container and extract "
        "its HTTP status, title, and visible text excerpt."
    )
    safety = (
        "Runs in a dedicated 768 MB browser-sandbox container with SSRF private-IP blocking "
        "and strict timeout bounds."
    )
    args_model: type[BaseModel] = BrowserInspectArgs
    consequential = False

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: BaseModel) -> dict[str, Any]:
        assert isinstance(arguments, BrowserInspectArgs)
        return await self.execute(arguments)

    async def execute(self, args: BrowserInspectArgs) -> dict[str, Any]:
        url = os.environ.get("BROWSER_SANDBOX_URL", "").rstrip("/")
        token = os.environ.get("SANDBOX_TOKEN", "")
        if not url or not token:
            raise ToolError(
                "BROWSER_SANDBOX_URL and SANDBOX_TOKEN must be set to use browser.inspect",
                code="TOOL_NOT_CONFIGURED",
            )

        async with httpx.AsyncClient(
            transport=self._transport, timeout=args.timeout_seconds + 5.0
        ) as client:
            resp = await client.post(
                f"{url}/inspect",
                headers={"Authorization": f"Bearer {token}"},
                json={"url": args.url, "timeoutSeconds": args.timeout_seconds},
            )
        if resp.status_code >= 400:
            raise ToolError(
                f"Browser sandbox returned HTTP {resp.status_code}",
                code="BROWSER_INSPECT_FAILED",
            )
        return dict(resp.json())
