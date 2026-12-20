import json

import pytest

from agentforge_engine.tools.github import GitHubCommentTool
from agentforge_engine.tools.registry import (
    ApprovalRequired,
    ToolError,
    ToolInputError,
    ToolRegistry,
)
from agentforge_engine.tools.sandbox import CodeExecuteTool
from agentforge_engine.tools.slack import SlackWebhookTool
from tests.http_stub import StubServer


def registry_with(*tools: object) -> ToolRegistry:
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)  # type: ignore[arg-type]
    return registry


async def test_slack_posts_to_the_configured_webhook(monkeypatch: pytest.MonkeyPatch) -> None:
    with StubServer(status=200, body=b"ok") as stub:
        monkeypatch.setenv("SLACK_WEBHOOK_URL", f"{stub.url}/hooks/T000/B000/xyz")
        registry = registry_with(SlackWebhookTool())

        result = await registry.execute(
            "slack.post_message",
            {"text": "Deploy finished"},
            approved=frozenset({"slack.post_message"}),
        )

    assert result == {"status": "sent", "statusCode": 200}
    request = stub.requests[0]
    assert request.path == "/hooks/T000/B000/xyz"
    assert json.loads(request.body) == {"text": "Deploy finished"}
    assert "authorization" not in request.headers


async def test_slack_requires_approval_and_never_calls_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with StubServer() as stub:
        monkeypatch.setenv("SLACK_WEBHOOK_URL", stub.url)
        registry = registry_with(SlackWebhookTool())

        with pytest.raises(ApprovalRequired) as raised:
            await registry.execute("slack.post_message", {"text": "hello"})

    assert raised.value.code == "APPROVAL_REQUIRED"
    assert stub.requests == []


async def test_slack_reports_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)

    with pytest.raises(ToolError) as raised:
        await registry_with(SlackWebhookTool()).execute(
            "slack.post_message", {"text": "hi"}, approved=frozenset({"slack.post_message"})
        )

    assert raised.value.code == "SLACK_NOT_CONFIGURED"


async def test_slack_surfaces_provider_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    with StubServer(status=500) as stub:
        monkeypatch.setenv("SLACK_WEBHOOK_URL", stub.url)

        with pytest.raises(ToolError) as raised:
            await registry_with(SlackWebhookTool()).execute(
                "slack.post_message", {"text": "hi"}, approved=frozenset({"slack.post_message"})
            )

    assert raised.value.code == "SLACK_ERROR"


async def test_github_creates_a_comment_with_the_server_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b'{"id": 77, "html_url": "https://github.com/acme/widgets/issues/7#issuecomment-77"}'
    with StubServer(status=201, body=body) as stub:
        monkeypatch.setenv("GITHUB_API_BASE", stub.url)
        monkeypatch.setenv("GITHUB_TOKEN", "test-token")

        result = await registry_with(GitHubCommentTool()).execute(
            "github.create_comment",
            {"repo": "acme/widgets", "issue_number": 7, "body": "Looks good"},
            approved=frozenset({"github.create_comment"}),
        )

    assert result["commentId"] == 77
    request = stub.requests[0]
    assert request.path == "/repos/acme/widgets/issues/7/comments"
    assert request.headers["authorization"] == "Bearer test-token"
    assert json.loads(request.body) == {"body": "Looks good"}


async def test_github_rejects_path_tricks_and_missing_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = registry_with(GitHubCommentTool())

    with pytest.raises(ToolInputError):
        await registry.execute(
            "github.create_comment",
            {"repo": "acme/..", "issue_number": 7, "body": "x"},
            approved=frozenset({"github.create_comment"}),
        )

    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(ToolError) as raised:
        await registry.execute(
            "github.create_comment",
            {"repo": "acme/widgets", "issue_number": 7, "body": "x"},
            approved=frozenset({"github.create_comment"}),
        )
    assert raised.value.code == "GITHUB_NOT_CONFIGURED"


async def test_github_maps_unauthorized(monkeypatch: pytest.MonkeyPatch) -> None:
    with StubServer(status=401, body=b'{"message": "Bad credentials"}') as stub:
        monkeypatch.setenv("GITHUB_API_BASE", stub.url)
        monkeypatch.setenv("GITHUB_TOKEN", "expired")

        with pytest.raises(ToolError) as raised:
            await registry_with(GitHubCommentTool()).execute(
                "github.create_comment",
                {"repo": "acme/widgets", "issue_number": 7, "body": "x"},
                approved=frozenset({"github.create_comment"}),
            )

    assert raised.value.code == "GITHUB_UNAUTHORIZED"


async def test_code_execution_forwards_to_the_sandbox_with_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b'{"stdout": "42\\n", "stderr": "", "exitCode": 0, "timedOut": false, "durationMs": 12}'
    with StubServer(status=200, body=body) as stub:
        monkeypatch.setenv("SANDBOX_URL", stub.url)
        monkeypatch.setenv("SANDBOX_TOKEN", "sandbox-secret")

        result = await registry_with(CodeExecuteTool()).execute(
            "code.execute",
            {"code": "print(42)", "timeout_seconds": 2},
            approved=frozenset({"code.execute"}),
        )

    assert result["stdout"] == "42\n"
    assert result["timedOut"] is False
    request = stub.requests[0]
    assert request.path == "/execute"
    assert request.headers["x-sandbox-token"] == "sandbox-secret"
    assert json.loads(request.body) == {"code": "print(42)", "timeoutSeconds": 2.0}


async def test_code_execution_needs_configuration_and_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SANDBOX_URL", raising=False)
    monkeypatch.delenv("SANDBOX_TOKEN", raising=False)
    registry = registry_with(CodeExecuteTool())

    with pytest.raises(ApprovalRequired):
        await registry.execute("code.execute", {"code": "print(1)"})

    with pytest.raises(ToolError) as raised:
        await registry.execute(
            "code.execute", {"code": "print(1)"}, approved=frozenset({"code.execute"})
        )
    assert raised.value.code == "SANDBOX_UNAVAILABLE"
