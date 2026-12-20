"""GitHub issue comment tool.

`GITHUB_API_BASE` exists so tests can point at a local stub; production uses the
public API. The token stays on the server. Commenting is a consequential
external action and needs an explicit per-run approval.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel, Field, field_validator

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError

DEFAULT_API_BASE = "https://api.github.com"


class GitHubCommentArgs(ToolInput):
    repo: str = Field(min_length=3, max_length=200, pattern=r"^[\w.-]+/[\w.-]+$")
    issue_number: int = Field(ge=1, le=10_000_000)
    body: str = Field(min_length=1, max_length=5_000)

    @field_validator("repo")
    @classmethod
    def _reject_dot_segments(cls, value: str) -> str:
        owner, name = value.split("/", 1)
        if owner in {".", ".."} or name in {".", ".."}:
            raise ValueError("repo must be owner/name without dot segments")
        return value


class GitHubCommentTool:
    name = "github.create_comment"
    description = "Create a comment on a GitHub issue or pull request."
    safety = (
        "Posts with GITHUB_TOKEN, which stays on the server and is never returned. "
        "The API base is fixed by configuration, not by tool input. Requires explicit approval."
    )
    consequential = True
    args_model: type[BaseModel] = GitHubCommentArgs

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: Any) -> dict[str, Any]:
        token = os.environ.get("GITHUB_TOKEN", "")
        if not token:
            raise ToolError(
                "GitHub is not configured (GITHUB_TOKEN is required)",
                code="GITHUB_NOT_CONFIGURED",
            )
        base = os.environ.get("GITHUB_API_BASE", DEFAULT_API_BASE).rstrip("/")
        url = f"/repos/{arguments.repo}/issues/{arguments.issue_number}/comments"
        try:
            async with httpx.AsyncClient(
                base_url=base,
                timeout=httpx.Timeout(15.0),
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    url,
                    json={"body": arguments.body},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                )
        except httpx.HTTPError as exc:
            raise ToolError(
                f"GitHub request failed with {type(exc).__name__}", code="GITHUB_ERROR"
            ) from exc
        if response.status_code == 401:
            raise ToolError("GitHub rejected the configured token", code="GITHUB_UNAUTHORIZED")
        if response.status_code >= 400:
            raise ToolError(f"GitHub returned HTTP {response.status_code}", code="GITHUB_ERROR")
        try:
            body = response.json()
        except ValueError:
            body = {}
        return {
            "status": "created",
            "commentId": body.get("id"),
            "htmlUrl": body.get("html_url"),
        }
