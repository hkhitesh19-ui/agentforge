export type ParsedToolInput =
  | { ok: true; value: Record<string, unknown> }
  | { ok: false; error: string };

/** Tool arguments must be a JSON object; arrays and scalars are rejected. */
export function parseToolInput(text: string): ParsedToolInput {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, error: "Input must be valid JSON." };
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return { ok: false, error: "Input must be a JSON object." };
  }
  return { ok: true, value: parsed as Record<string, unknown> };
}

export const TOOL_EXAMPLES: Record<string, Record<string, unknown>> = {
  "demo.appointment_slots": { clinician: "Dr. Rao" },
  "demo.order_status": { order_id: "1001" },
  "http.request": { url: "https://example.com/" },
  "orders.lookup": { question: "Where is order 1001?" },
  "support.create_handoff": { question: "Where is order 9999?", reason: "order_not_found" },
  "sql.query_readonly": {
    query:
      "SELECT product, SUM(units) AS units FROM sales GROUP BY product ORDER BY units DESC",
  },
  "web.search": { query: "agent workflows" },
  "docs.search": { query: "parental leave" },
  "code.execute": { code: "print(6 * 7)" },
  "slack.post_message": { text: "AgentForge test message" },
  "github.create_comment": {
    repo: "owner/repo",
    issue_number: 1,
    body: "Review note from AgentForge",
  },
};

export function exampleInput(name: string): Record<string, unknown> {
  return TOOL_EXAMPLES[name] ?? {};
}
