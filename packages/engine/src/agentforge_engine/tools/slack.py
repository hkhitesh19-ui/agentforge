"""Slack webhook tool.

The webhook URL is read from `SLACK_WEBHOOK_URL` and never returned to the
browser or written to an event. Posting is a consequential external action, so
the registry refuses to run it without an explicit per-run approval.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError


class SlackMessageArgs(ToolInput):
    text: str = Field(min_length=1, max_length=3_000)


class SlackWebhookTool:
    name = "slack.post_message"
    description = "Post a plain-text message to the configured Slack webhook."
    safety = (
        "Posts to the webhook in SLACK_WEBHOOK_URL, which is never returned or logged. "
        "Requires explicit approval."
    )
    consequential = True
    args_model: type[BaseModel] = SlackMessageArgs

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: Any) -> dict[str, Any]:
        webhook = os.environ.get("SLACK_WEBHOOK_URL", "")
        if not webhook:
            raise ToolError(
                "Slack is not configured (SLACK_WEBHOOK_URL is required)",
                code="SLACK_NOT_CONFIGURED",
            )
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10.0),
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(webhook, json={"text": arguments.text})
        except httpx.HTTPError as exc:
            raise ToolError(
                f"Slack request failed with {type(exc).__name__}", code="SLACK_ERROR"
            ) from exc
        if response.status_code >= 400:
            raise ToolError(f"Slack returned HTTP {response.status_code}", code="SLACK_ERROR")
        return {"status": "sent", "statusCode": response.status_code}
