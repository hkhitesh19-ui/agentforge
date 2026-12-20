from typing import Any

from agentforge_engine import RunPayload
from agentforge_engine.compiler import RunResult

from worker.sessions import MAX_TRANSCRIPT_MESSAGES, input_text, output_text


def make_result(output: Any) -> RunResult:
    return RunResult(
        status="succeeded",
        provider="mock",
        model="mock-llm",
        output=output,
        steps=[],
        tool_calls=[],
        usage=None,
        error=None,
    )


def make_payload(input_value: dict[str, Any]) -> RunPayload:
    return RunPayload(
        run_id="run-1",
        graph={"schemaVersion": "1", "name": "x", "nodes": [], "edges": []},
        input=input_value,
        session_id="session-1",
    )


def test_input_text_prefers_the_question_field() -> None:
    payload = make_payload({"question": "  Where is order 1001?  ", "other": 1})

    assert input_text(payload) == "Where is order 1001?"


def test_input_text_falls_back_to_json() -> None:
    payload = make_payload({"orderId": "1001"})

    assert input_text(payload) == '{"orderId": "1001"}'


def test_output_text_handles_common_shapes() -> None:
    assert output_text(make_result({"text": "It shipped."})) == "It shipped."
    assert output_text(make_result({"answer": "Yes"})) == "Yes"
    assert output_text(make_result("plain")) == "plain"
    assert output_text(make_result({"result": {"rows": []}})) == '{"result": {"rows": []}}'
    assert output_text(make_result(None)) == ""


def test_transcript_is_bounded() -> None:
    assert MAX_TRANSCRIPT_MESSAGES == 50
