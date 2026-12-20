"""Use-case templates shipped with the product.

Each template is a complete workflow graph that passes the shared validator.
`status` is honest about what can run today:

- `runnable`: every node executes with no external configuration.
- `needs-configuration`: the graph is valid, but a tool needs credentials or
  ingested data before a run can succeed.

`approvals` lists consequential tools the run must approve explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    use_case: str
    summary: str
    status: str
    requirements: tuple[str, ...]
    approvals: tuple[str, ...]
    graph: dict[str, Any]


def _node(
    node_id: str,
    node_type: str,
    x: int,
    y: int,
    config: dict[str, Any] | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": {"x": x, "y": y}}
    if config is not None:
        node["config"] = config
    if label is not None:
        node["label"] = label
    return node


def _edge(
    edge_id: str, source: str, target: str, source_handle: str | None = None
) -> dict[str, Any]:
    edge: dict[str, Any] = {"id": edge_id, "source": source, "target": target}
    if source_handle is not None:
        edge["sourceHandle"] = source_handle
    return edge


def _settings(max_steps: int = 12) -> dict[str, Any]:
    return {"maxSteps": max_steps, "timeoutMs": 30_000}


SHOP_ORDER = {
    "schemaVersion": "1",
    "name": "Shop order assistant",
    "description": "Answers order-status questions and creates a support ticket when it cannot.",
    "nodes": [
        _node(
            "start",
            "start",
            0,
            160,
            {"inputExample": {"question": "Where is order 1001?"}},
        ),
        _node(
            "lookup",
            "tool",
            220,
            80,
            {"toolName": "orders.lookup", "arguments": {"question": "input.question"}},
            "Look up order",
        ),
        _node(
            "check",
            "condition",
            440,
            80,
            {"expression": "output.result.found == True"},
            "Order found?",
        ),
        _node(
            "answer",
            "llm",
            660,
            20,
            {
                "systemPrompt": (
                    "Using the tool result, tell the customer the order status in one short "
                    "sentence. Mention the carrier and tracking number when present. Never "
                    "invent details that are not in the tool result."
                )
            },
            "Summarize status",
        ),
        _node(
            "handoff",
            "tool",
            660,
            240,
            {
                "toolName": "support.create_handoff",
                "arguments": {
                    "question": "input.question",
                    "reason": "order_not_found",
                },
            },
            "Create ticket",
        ),
        _node(
            "handoff_reply",
            "llm",
            880,
            240,
            {
                "systemPrompt": (
                    "Tell the customer a support ticket was created and a person will follow "
                    "up. Include the ticket id from the tool result. Do not guess the order "
                    "status."
                )
            },
            "Explain handoff",
        ),
        _node("end", "end", 1100, 120),
    ],
    "edges": [
        _edge("e1", "start", "lookup"),
        _edge("e2", "lookup", "check"),
        _edge("e3", "check", "answer", "true"),
        _edge("e4", "answer", "end"),
        _edge("e5", "check", "handoff", "false"),
        _edge("e6", "handoff", "handoff_reply"),
        _edge("e7", "handoff_reply", "end"),
    ],
    "settings": _settings(),
}

CLINIC_APPOINTMENT = {
    "schemaVersion": "1",
    "name": "Clinic appointment assistant",
    "description": "Shows available demo appointment slots and asks the patient to confirm.",
    "nodes": [
        _node("start", "start", 0, 140, {"inputExample": {"question": "Any slots with Dr. Rao?"}}),
        _node(
            "slots",
            "tool",
            240,
            140,
            {"toolName": "demo.appointment_slots", "arguments": {}},
            "List slots",
        ),
        _node(
            "reply",
            "llm",
            480,
            140,
            {
                "systemPrompt": (
                    "List the available slots, state that nothing has been booked yet, and ask "
                    "the patient to confirm which slot they want."
                )
            },
            "Ask for confirmation",
        ),
        _node("end", "end", 720, 140),
    ],
    "edges": [
        _edge("e1", "start", "slots"),
        _edge("e2", "slots", "reply"),
        _edge("e3", "reply", "end"),
    ],
    "settings": _settings(8),
}

HR_POLICY = {
    "schemaVersion": "1",
    "name": "HR policy assistant",
    "description": "Answers policy questions from ingested documents and cites the source title.",
    "nodes": [
        _node(
            "start",
            "start",
            0,
            140,
            {"inputExample": {"question": "How many vacation days do I get?"}},
        ),
        _node(
            "retrieve",
            "tool",
            240,
            140,
            {"toolName": "docs.search", "arguments": {"query": "input.question", "limit": 3}},
            "Retrieve policy",
        ),
        _node(
            "answer",
            "llm",
            480,
            140,
            {
                "systemPrompt": (
                    "Answer using only the retrieved passages and name the document title. If "
                    "the passages do not contain the answer, say so."
                )
            },
            "Answer with sources",
        ),
        _node("end", "end", 720, 140),
    ],
    "edges": [
        _edge("e1", "start", "retrieve"),
        _edge("e2", "retrieve", "answer"),
        _edge("e3", "answer", "end"),
    ],
    "settings": _settings(8),
}

SALES_REPORT = {
    "schemaVersion": "1",
    "name": "Sales report assistant",
    "description": "Runs one read-only SQL query against the demo dataset and summarizes it.",
    "nodes": [
        _node(
            "start", "start", 0, 140, {"inputExample": {"question": "Which products sold most?"}}
        ),
        _node(
            "query",
            "tool",
            240,
            140,
            {
                "toolName": "sql.query_readonly",
                "arguments": {
                    "query": (
                        "SELECT product, SUM(units) AS units FROM sales "
                        "GROUP BY product ORDER BY units DESC LIMIT 3"
                    )
                },
            },
            "Top products",
        ),
        _node(
            "summary",
            "llm",
            480,
            140,
            {"systemPrompt": "Summarize the query rows in two sentences. Do not invent numbers."},
            "Summarize",
        ),
        _node("end", "end", 720, 140),
    ],
    "edges": [
        _edge("e1", "start", "query"),
        _edge("e2", "query", "summary"),
        _edge("e3", "summary", "end"),
    ],
    "settings": _settings(8),
}

CODE_REVIEW = {
    "schemaVersion": "1",
    "name": "Code review assistant",
    "description": (
        "Drafts a review comment and posts it only when the run approves the GitHub tool."
    ),
    "nodes": [
        _node(
            "start",
            "start",
            0,
            140,
            {
                "inputExample": {
                    "repo": "octocat/hello-world",
                    "issueNumber": 1,
                    "comment": "Consider handling the empty case.",
                }
            },
        ),
        _node(
            "review",
            "llm",
            240,
            140,
            {
                "systemPrompt": (
                    "Review the submitted change. Return one concise comment with the most "
                    "important risk. Do not claim tests were run."
                )
            },
            "Draft review",
        ),
        _node(
            "post",
            "tool",
            480,
            140,
            {
                "toolName": "github.create_comment",
                "arguments": {
                    "repo": "input.repo",
                    "issue_number": "input.issueNumber",
                    "body": "input.comment",
                },
            },
            "Post comment",
        ),
        _node("end", "end", 720, 140),
    ],
    "edges": [
        _edge("e1", "start", "review"),
        _edge("e2", "review", "post"),
        _edge("e3", "post", "end"),
    ],
    "settings": _settings(8),
}

TEMPLATES: tuple[Template, ...] = (
    Template(
        id="shop-order-assistant",
        title="Shop order assistant",
        use_case="A",
        summary=(
            "Looks an order up over HTTP, summarizes the status, and creates a support ticket "
            "when the order cannot be resolved."
        ),
        status="runnable",
        requirements=(
            "Calls the bundled order service (ORDER_API_URL, ORDER_API_TOKEN), which ships in "
            "docker compose with seeded orders 1001-1003.",
            "Unknown orders create a real ticket in the order service; no external helpdesk is "
            "connected.",
        ),
        approvals=(),
        graph=SHOP_ORDER,
    ),
    Template(
        id="clinic-appointment-assistant",
        title="Clinic appointment assistant",
        use_case="B",
        summary=(
            "Lists demo appointment slots and asks the patient to confirm before anything else "
            "happens."
        ),
        status="runnable",
        requirements=(
            "Runs with demo.appointment_slots fixture data.",
            "No booking is performed: the tool returns booked=false and the reply asks for "
            "confirmation. A real calendar integration is not implemented.",
        ),
        approvals=(),
        graph=CLINIC_APPOINTMENT,
    ),
    Template(
        id="hr-policy-assistant",
        title="HR policy assistant",
        use_case="C",
        summary=(
            "Retrieves policy passages from ingested documents and answers with the source title."
        ),
        status="needs-configuration",
        requirements=(
            "Upload policy documents through /api/v1/documents before running.",
            "Retrieval uses the deterministic lexical embedding, not a semantic model.",
        ),
        approvals=(),
        graph=HR_POLICY,
    ),
    Template(
        id="sales-report-assistant",
        title="Sales report assistant",
        use_case="D",
        summary="Runs a fixed read-only query over the local demo sales table and summarizes it.",
        status="runnable",
        requirements=(
            "Uses the bundled SQLite demo dataset only; no production database connector.",
        ),
        approvals=(),
        graph=SALES_REPORT,
    ),
    Template(
        id="code-review-assistant",
        title="Code review assistant",
        use_case="E",
        summary="Drafts a review comment and posts it to GitHub only with approval and a token.",
        status="needs-configuration",
        requirements=(
            "Set GITHUB_TOKEN on the worker.",
            "Approve github.create_comment on the run, or the run fails with APPROVAL_REQUIRED.",
            "Posts a comment only; it does not create commits, branches or pull requests.",
        ),
        approvals=("github.create_comment",),
        graph=CODE_REVIEW,
    ),
)


def template_by_id(template_id: str) -> Template | None:
    return next((item for item in TEMPLATES if item.id == template_id), None)
