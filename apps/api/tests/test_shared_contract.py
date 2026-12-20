from collections.abc import Callable
from typing import Any

from agentforge_schema import WORKFLOW_SCHEMA_VERSION, validate_workflow_graph


def test_api_uses_the_same_contract_as_the_web_app(
    load_fixture: Callable[[str], Any],
) -> None:
    result = validate_workflow_graph(load_fixture("valid/branching.json"))

    assert result.ok is True
    payload = result.model_dump(by_alias=True)
    assert payload["graph"]["schemaVersion"] == WORKFLOW_SCHEMA_VERSION


def test_api_rejects_an_unflagged_cycle_with_a_typed_issue(
    load_fixture: Callable[[str], Any],
) -> None:
    result = validate_workflow_graph(load_fixture("invalid/cycle-without-loop-flag.json"))

    assert result.ok is False
    payload = result.model_dump(by_alias=True, exclude_none=True)
    codes = {issue["code"] for issue in payload["issues"]}
    assert "UNEXPECTED_CYCLE" in codes
