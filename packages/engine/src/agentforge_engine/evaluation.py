"""Deterministic checks over a workflow result.

Evaluation cases carry an `expected` object. Every check is explicit and returns
a human-readable detail, so a score can be explained without re-running the case.
The optional LLM judge is a pluggable callable; when none is supplied the check
is reported as skipped instead of being silently counted as a pass.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from agentforge_engine.compiler import RunResult

Judge = Callable[[str, str], Awaitable[tuple[bool, str]]]


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str
    skipped: bool = False


def output_text(result: RunResult) -> str:
    """Serialize the run output so text checks see every produced value."""
    return json.dumps(result.output, sort_keys=True, default=str)


def _string_list(expected: Mapping[str, Any], key: str) -> list[str]:
    value = expected.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


async def evaluate_case(
    expected: Mapping[str, Any],
    result: RunResult,
    *,
    duration_ms: int,
    judge: Judge | None = None,
) -> tuple[str, float, list[CheckResult]]:
    """Return (status, score, checks). Status is passed, failed or error."""
    checks: list[CheckResult] = []
    text = output_text(result)
    lowered = text.lower()

    wanted_status = str(expected.get("status", "succeeded"))
    checks.append(
        CheckResult(
            name="status",
            passed=result.status == wanted_status,
            detail=f"expected {wanted_status}, got {result.status}",
        )
    )

    for needle in _string_list(expected, "contains"):
        found = needle.lower() in lowered
        checks.append(
            CheckResult(
                name="contains",
                passed=found,
                detail=f"{'found' if found else 'missing'}: {needle}",
            )
        )

    for needle in _string_list(expected, "notContains"):
        absent = needle.lower() not in lowered
        checks.append(
            CheckResult(
                name="notContains",
                passed=absent,
                detail=f"{'absent' if absent else 'present'}: {needle}",
            )
        )

    called = [call.tool_name for call in result.tool_calls]
    for tool in _string_list(expected, "tools"):
        checks.append(
            CheckResult(
                name="tools",
                passed=tool in called,
                detail=f"{tool}: {'called' if tool in called else 'not called'}; called={called}",
            )
        )

    max_duration = expected.get("maxDurationMs")
    if max_duration is not None:
        limit = int(max_duration)
        checks.append(
            CheckResult(
                name="maxDurationMs",
                passed=duration_ms <= limit,
                detail=f"{duration_ms} ms against a {limit} ms limit",
            )
        )

    max_steps = expected.get("maxSteps")
    if max_steps is not None:
        limit = int(max_steps)
        checks.append(
            CheckResult(
                name="maxSteps",
                passed=len(result.steps) <= limit,
                detail=f"{len(result.steps)} steps against a {limit} step limit",
            )
        )

    judge_spec = expected.get("judge")
    if judge_spec is not None:
        criteria = str(judge_spec.get("criteria", "")) if isinstance(judge_spec, dict) else ""
        if judge is None:
            checks.append(
                CheckResult(
                    name="llmJudge",
                    passed=False,
                    detail="LLM judge is not configured for this deployment",
                    skipped=True,
                )
            )
        else:
            passed, detail = await judge(criteria, text)
            checks.append(CheckResult(name="llmJudge", passed=passed, detail=detail))

    considered = [check for check in checks if not check.skipped]
    passed_checks = sum(1 for check in considered if check.passed)
    score = passed_checks / len(considered) if considered else 0.0
    status = "passed" if considered and passed_checks == len(considered) else "failed"
    return status, score, checks
