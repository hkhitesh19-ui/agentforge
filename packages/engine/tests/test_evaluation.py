from datetime import UTC, datetime

from agentforge_engine.compiler import NodeStep, RunResult, ToolCallRecord
from agentforge_engine.evaluation import evaluate_case


def make_result(
    *,
    status: str = "succeeded",
    output: object = None,
    tools: tuple[str, ...] = (),
    steps: int = 2,
) -> RunResult:
    started = datetime.now(UTC)
    return RunResult(
        status=status,  # type: ignore[arg-type]
        provider="mock",
        model="mock",
        output={"text": "order 1001 is shipped"} if output is None else output,
        steps=[
            NodeStep(
                node_id=f"n{index}",
                node_type="llm",
                status="ok",
                started_at=started,
                duration_ms=1,
                summary="ok",
            )
            for index in range(steps)
        ],
        tool_calls=[ToolCallRecord(tool_name=name, status="ok", duration_ms=1) for name in tools],
        usage=None,
        error=None,
    )


async def test_all_checks_pass_and_score_is_one() -> None:
    status, score, checks = await evaluate_case(
        {"contains": ["shipped"], "tools": ["demo.order_status"], "maxSteps": 3},
        make_result(tools=("demo.order_status",)),
        duration_ms=12,
    )

    assert status == "passed"
    assert score == 1.0
    assert [check.name for check in checks] == ["status", "contains", "tools", "maxSteps"]


async def test_failed_check_lowers_the_score_and_explains_why() -> None:
    status, score, checks = await evaluate_case(
        {"contains": ["refunded"], "tools": ["demo.order_status"], "maxDurationMs": 5},
        make_result(),
        duration_ms=50,
    )

    assert status == "failed"
    assert score == 0.25
    details = {check.name: check.detail for check in checks}
    assert "missing: refunded" in details["contains"]
    assert "not called" in details["tools"]
    assert "50 ms" in details["maxDurationMs"]


async def test_status_mismatch_is_a_failed_case() -> None:
    status, score, _ = await evaluate_case({}, make_result(status="failed"), duration_ms=1)

    assert status == "failed"
    assert score == 0.0


async def test_judge_without_a_provider_is_skipped_not_passed() -> None:
    status, score, checks = await evaluate_case(
        {"judge": {"criteria": "answers politely"}},
        make_result(),
        duration_ms=1,
    )

    assert status == "passed"
    assert score == 1.0
    judge = next(check for check in checks if check.name == "llmJudge")
    assert judge.skipped is True
    assert "not configured" in judge.detail


async def test_judge_callable_is_used_when_supplied() -> None:
    async def judge(criteria: str, text: str) -> tuple[bool, str]:
        return "polite" in criteria and "shipped" in text, f"judged {criteria}"

    status, score, checks = await evaluate_case(
        {"judge": {"criteria": "polite"}},
        make_result(),
        duration_ms=1,
        judge=judge,
    )

    assert status == "passed"
    assert score == 1.0
    assert checks[-1].detail == "judged polite"
