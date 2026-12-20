"""Fixture-parity tests for the Pydantic mirror.

The manifest in `packages/shared-schema/fixtures` is also consumed by the Zod
test suite. If one side drifts, one of the two suites fails.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agentforge_schema import (
    WORKFLOW_SCHEMA_VERSION,
    WorkflowGraph,
    validate_workflow_graph,
)

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
MANIFEST = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
CASES: list[dict[str, Any]] = MANIFEST["cases"]


def read_fixture(relative_path: str) -> Any:
    return json.loads((FIXTURES_DIR / relative_path).read_text(encoding="utf-8"))


def test_manifest_covers_both_outcomes() -> None:
    assert any(case["valid"] for case in CASES)
    assert any(not case["valid"] for case in CASES)


@pytest.mark.parametrize("case", CASES, ids=[case["file"] for case in CASES])
def test_fixture_matches_expected_outcome(case: dict[str, Any]) -> None:
    result = validate_workflow_graph(read_fixture(case["file"]))

    assert result.ok is case["valid"]
    if not case["valid"]:
        codes = {issue.code for issue in result.issues}
        for expected in case["errors"]:
            assert expected in codes, f"expected {expected}, got {sorted(codes)}"


def test_defaults_match_the_zod_side() -> None:
    graph = WorkflowGraph.model_validate(read_fixture("valid/branching.json"))

    assert graph.schema_version == WORKFLOW_SCHEMA_VERSION
    assert graph.settings.max_steps == 20
    assert graph.settings.timeout_ms == 60_000
    assert all(edge.is_loop is False for edge in graph.edges)


def test_loop_limit_is_preserved() -> None:
    result = validate_workflow_graph(read_fixture("valid/loop-with-limit.json"))

    assert result.ok is True
    assert result.graph is not None
    assert result.graph.settings.max_iterations == 5


def test_unknown_fields_are_rejected_not_dropped() -> None:
    document = read_fixture("valid/basic-linear.json")
    document["unexpectedField"] = True

    result = validate_workflow_graph(document)

    assert result.ok is False
    assert "INVALID_DOCUMENT" in {issue.code for issue in result.issues}


def test_unknown_node_config_key_is_rejected() -> None:
    document = read_fixture("valid/basic-linear.json")
    document["nodes"][1]["config"]["magicKey"] = "nope"

    result = validate_workflow_graph(document)

    assert result.ok is False
    assert result.issues[0].code == "INVALID_DOCUMENT"
    path = result.issues[0].path
    assert path is not None
    # Pydantic includes the union discriminator in the location: nodes.1.llm.config.magicKey
    assert path.startswith("nodes.1.")
    assert "config" in path


def test_issues_serialize_with_camel_case_for_the_api() -> None:
    result = validate_workflow_graph(read_fixture("invalid/self-loop.json"))

    payload = result.model_dump(by_alias=True, exclude_none=True)

    assert payload["ok"] is False
    assert payload["issues"][0]["code"] == "SELF_LOOP"
    assert "nodeId" in payload["issues"][0]
    assert "edgeId" in payload["issues"][0]


def test_non_object_documents_are_rejected_cleanly() -> None:
    result = validate_workflow_graph(["not", "a", "workflow"])

    assert result.ok is False
    assert result.issues[0].code == "INVALID_DOCUMENT"


def test_strict_types_reject_stringly_numbers() -> None:
    document = read_fixture("valid/basic-linear.json")
    document["settings"]["maxSteps"] = "8"

    with pytest.raises(ValidationError):
        WorkflowGraph.model_validate(document)
