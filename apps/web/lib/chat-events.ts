/**
 * Pure reducer for run events received over SSE.
 *
 * Keeping this out of the component makes ordering, deduplication and error
 * handling testable without a browser or a server.
 */

export type ChatStatus = "idle" | "running" | "succeeded" | "failed" | "cancelled";

export interface ChatStep {
  nodeId: string;
  nodeType: string;
  status: "ok" | "error";
  durationMs: number;
  summary: string;
  errorCode?: string;
}

export interface ChatToolCall {
  toolName: string;
  status: "ok" | "error";
  durationMs: number;
}

export interface ChatState {
  status: ChatStatus;
  answer: string;
  steps: ChatStep[];
  toolCalls: ChatToolCall[];
  error: string | null;
  lastSeq: number;
}

export interface RunEvent {
  type: string;
  seq: number;
  runId?: string;
  nodeId?: string;
  nodeType?: string;
  delta?: string;
  toolName?: string;
  status?: string;
  durationMs?: number;
  summary?: string;
  errorCode?: string;
  code?: string;
  message?: string;
  output?: unknown;
}

export const initialChatState: ChatState = {
  status: "idle",
  answer: "",
  steps: [],
  toolCalls: [],
  error: null,
  lastSeq: 0,
};

function terminalStatus(value: string | undefined): ChatStatus {
  if (value === "succeeded") return "succeeded";
  if (value === "cancelled") return "cancelled";
  return "failed";
}

export function reduceChatEvent(state: ChatState, event: RunEvent): ChatState {
  if (typeof event.seq === "number" && event.seq <= state.lastSeq) {
    return state;
  }
  const next: ChatState = { ...state, lastSeq: event.seq ?? state.lastSeq };

  switch (event.type) {
    case "node_start":
      return { ...next, status: "running" };
    case "token":
      return { ...next, answer: next.answer + (event.delta ?? "") };
    case "node_end":
      return {
        ...next,
        steps: [
          ...next.steps,
          {
            nodeId: event.nodeId ?? "",
            nodeType: event.nodeType ?? "",
            status: event.status === "error" ? "error" : "ok",
            durationMs: event.durationMs ?? 0,
            summary: event.summary ?? "",
            errorCode: event.errorCode,
          },
        ],
      };
    case "tool_call":
      return {
        ...next,
        toolCalls: [
          ...next.toolCalls,
          { toolName: event.toolName ?? "", status: "ok", durationMs: 0 },
        ],
      };
    case "tool_result": {
      const toolCalls = [...next.toolCalls];
      for (let index = toolCalls.length - 1; index >= 0; index -= 1) {
        if (toolCalls[index].toolName === event.toolName) {
          toolCalls[index] = {
            toolName: event.toolName ?? "",
            status: event.status === "error" ? "error" : "ok",
            durationMs: event.durationMs ?? 0,
          };
          break;
        }
      }
      return { ...next, toolCalls };
    }
    case "error":
      return {
        ...next,
        status: "failed",
        error: event.message ?? event.code ?? "Run failed",
      };
    case "done": {
      const status = terminalStatus(event.status);
      const output = typeof event.output === "string" ? event.output : undefined;
      const error =
        status === "succeeded"
          ? null
          : (next.error ?? (status === "cancelled" ? "Run cancelled" : "Run failed"));
      return { ...next, status, answer: output ?? next.answer, error };
    }
    default:
      return next;
  }
}

export interface SseFrame {
  id?: string;
  data?: string;
}

export function parseSseBlock(block: string): SseFrame | null {
  const frame: SseFrame = {};
  for (const rawLine of block.split("\n")) {
    const line = rawLine.replace(/\r$/, "");
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "id") frame.id = value;
    if (field === "data") {
      frame.data = frame.data === undefined ? value : `${frame.data}\n${value}`;
    }
  }
  return frame.data === undefined && frame.id === undefined ? null : frame;
}

export function parseRunEvent(data: string): RunEvent | null {
  try {
    const parsed: unknown = JSON.parse(data);
    if (
      typeof parsed === "object" &&
      parsed !== null &&
      typeof (parsed as { type?: unknown }).type === "string"
    ) {
      return parsed as RunEvent;
    }
    return null;
  } catch {
    return null;
  }
}
