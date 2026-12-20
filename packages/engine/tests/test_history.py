from agentforge_engine.history import parse_history


def event(kind: str, at: str, **fields: object) -> dict[str, object]:
    return {"type": kind, "at": at, **fields}


def test_pairs_node_starts_with_ends_in_order() -> None:
    parsed = parse_history(
        [
            event("node_start", "2026-01-01T00:00:00+00:00", nodeId="start", nodeType="start"),
            event(
                "node_end",
                "2026-01-01T00:00:00.100000+00:00",
                nodeId="start",
                status="ok",
                durationMs=100,
                summary="entered",
            ),
            event("node_start", "2026-01-01T00:00:00.100000+00:00", nodeId="llm", nodeType="llm"),
            event(
                "node_end",
                "2026-01-01T00:00:00.400000+00:00",
                nodeId="llm",
                status="ok",
                durationMs=300,
                summary="answered",
            ),
            event("done", "2026-01-01T00:00:00.400000+00:00", status="succeeded"),
        ]
    )

    assert [step["node_id"] for step in parsed.steps] == ["start", "llm"]
    assert [step["node_type"] for step in parsed.steps] == ["start", "llm"]
    assert parsed.steps[1]["started_at"].isoformat() == "2026-01-01T00:00:00.100000+00:00"
    assert parsed.steps[1]["duration_ms"] == 300
    assert parsed.duration_ms == 400


def test_pairs_tool_calls_with_results() -> None:
    parsed = parse_history(
        [
            event("tool_call", "2026-01-01T00:00:00+00:00", toolName="demo.order_status"),
            event(
                "tool_result",
                "2026-01-01T00:00:00.050000+00:00",
                toolName="demo.order_status",
                status="ok",
                durationMs=50,
            ),
            event("tool_call", "2026-01-01T00:00:01+00:00", toolName="http.request"),
        ]
    )

    assert parsed.tool_calls == [
        {"seq": 0, "tool_name": "demo.order_status", "status": "ok", "duration_ms": 50}
    ]
    assert parsed.duration_ms == 1000


def test_end_without_start_still_records_a_step() -> None:
    parsed = parse_history(
        [event("node_end", "2026-01-01T00:00:00+00:00", nodeId="ghost", durationMs=5)]
    )

    assert parsed.steps[0]["node_id"] == "ghost"
    assert parsed.steps[0]["node_type"] == ""
    assert parsed.steps[0]["started_at"] is None
    assert parsed.steps[0]["status"] == "ok"


def test_missing_timestamps_leave_duration_unknown() -> None:
    parsed = parse_history(
        [
            {"type": "node_start", "nodeId": "start", "nodeType": "start"},
            {"type": "node_end", "nodeId": "start", "durationMs": 10},
        ]
    )

    assert parsed.duration_ms is None
    assert parsed.steps[0]["duration_ms"] == 10


def test_ignores_unknown_events_and_token_events() -> None:
    parsed = parse_history(
        [
            event("token", "2026-01-01T00:00:00+00:00", text="hi"),
            event("mystery", "2026-01-01T00:00:01+00:00"),
        ]
    )

    assert parsed.steps == []
    assert parsed.tool_calls == []
