import { describe, expect, it } from "vitest";

import {
  initialChatState,
  parseRunEvent,
  parseSseBlock,
  reduceChatEvent,
  type ChatState,
  type RunEvent,
} from "../lib/chat-events";

function apply(events: RunEvent[], start: ChatState = initialChatState): ChatState {
  return events.reduce(reduceChatEvent, start);
}

describe("reduceChatEvent", () => {
  it("accumulates token deltas in order", () => {
    const state = apply([
      { type: "node_start", seq: 1, nodeId: "answer" },
      { type: "token", seq: 2, delta: "Hello" },
      { type: "token", seq: 3, delta: " world" },
    ]);

    expect(state.answer).toBe("Hello world");
    expect(state.status).toBe("running");
  });

  it("records node steps with duration and status", () => {
    const state = apply([
      { type: "node_start", seq: 1, nodeId: "start", nodeType: "start" },
      { type: "node_end", seq: 2, nodeId: "start", nodeType: "start", status: "ok", durationMs: 4, summary: "received workflow input" },
    ]);

    expect(state.steps).toEqual([
      { nodeId: "start", nodeType: "start", status: "ok", durationMs: 4, summary: "received workflow input", errorCode: undefined },
    ]);
  });

  it("pairs a tool call with its result", () => {
    const state = apply([
      { type: "tool_call", seq: 1, nodeId: "lookup", toolName: "demo.order_status" },
      { type: "tool_result", seq: 2, nodeId: "lookup", toolName: "demo.order_status", status: "ok", durationMs: 3 },
    ]);

    expect(state.toolCalls).toEqual([
      { toolName: "demo.order_status", status: "ok", durationMs: 3 },
    ]);
  });

  it("marks a failed tool result", () => {
    const state = apply([
      { type: "tool_call", seq: 1, toolName: "demo.order_status" },
      { type: "tool_result", seq: 2, toolName: "demo.order_status", status: "error", durationMs: 1 },
    ]);

    expect(state.toolCalls[0].status).toBe("error");
  });

  it("captures an error event and the final status", () => {
    const state = apply([
      { type: "node_start", seq: 1, nodeId: "answer" },
      { type: "error", seq: 2, code: "STEP_LIMIT_EXCEEDED", message: "Workflow exceeded maxSteps=2" },
      { type: "done", seq: 3, status: "failed" },
    ]);

    expect(state.status).toBe("failed");
    expect(state.error).toBe("Workflow exceeded maxSteps=2");
  });

  it("uses the final output on success", () => {
    const state = apply([
      { type: "token", seq: 1, delta: "partial" },
      { type: "done", seq: 2, status: "succeeded", output: "final answer" },
    ]);

    expect(state.status).toBe("succeeded");
    expect(state.answer).toBe("final answer");
    expect(state.error).toBeNull();
  });

  it("reports cancellation honestly", () => {
    const state = apply([
      { type: "error", seq: 1, code: "CANCELLED", message: "Run was cancelled" },
      { type: "done", seq: 2, status: "cancelled" },
    ]);

    expect(state.status).toBe("cancelled");
  });

  it("ignores duplicate or out-of-order events", () => {
    const first = apply([{ type: "token", seq: 5, delta: "one" }]);
    const afterDuplicate = reduceChatEvent(first, { type: "token", seq: 5, delta: "one" });
    const afterOlder = reduceChatEvent(first, { type: "token", seq: 4, delta: "zero" });

    expect(afterDuplicate.answer).toBe("one");
    expect(afterOlder.answer).toBe("one");
  });
});

describe("parseSseBlock", () => {
  it("extracts the id and data fields", () => {
    const frame = parseSseBlock('id: 1730000000000-0\ndata: {"type":"token","seq":1,"delta":"hi"}');

    expect(frame).toEqual({ id: "1730000000000-0", data: '{"type":"token","seq":1,"delta":"hi"}' });
  });

  it("joins multi-line data fields", () => {
    expect(parseSseBlock("data: one\ndata: two")?.data).toBe("one\ntwo");
  });

  it("returns null for comment-only blocks", () => {
    expect(parseSseBlock(": keep-alive")).toBeNull();
  });
});

describe("parseRunEvent", () => {
  it("parses a run event", () => {
    expect(parseRunEvent('{"type":"done","seq":9,"status":"succeeded"}')?.status).toBe("succeeded");
  });

  it("rejects malformed JSON and payloads without a type", () => {
    expect(parseRunEvent("{")).toBeNull();
    expect(parseRunEvent('{"seq":1}')).toBeNull();
  });
});
