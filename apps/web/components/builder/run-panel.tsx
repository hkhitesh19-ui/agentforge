"use client";

import { useCallback, useRef, useState } from "react";

import { validateWorkflowGraph } from "@agentforge/shared-schema";

import { useBuilder } from "@/lib/builder/store";
import {
  initialChatState,
  parseRunEvent,
  reduceChatEvent,
  type ChatState,
} from "@/lib/chat-events";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

const statusStyles: Record<ChatState["status"], string> = {
  idle: "bg-secondary text-muted-foreground",
  running: "bg-blue-500/15 text-blue-300",
  succeeded: "bg-emerald-500/15 text-emerald-300",
  failed: "bg-red-500/15 text-red-300",
  cancelled: "bg-amber-500/15 text-amber-300",
};

export function RunPanel() {
  const graph = useBuilder((state) => state.graph);
  const validate = useBuilder((state) => state.validate);
  const issues = useBuilder((state) => state.issues);
  const [input, setInput] = useState('{"question": "Where is my order 1001?"}');
  const [state, setState] = useState<ChatState>(initialChatState);
  const [notice, setNotice] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [approvals, setApprovals] = useState("");
  const sourceRef = useRef<{ close: () => void } | null>(null);

  const run = useCallback(async () => {
    setNotice(null);
    setState(initialChatState);
    setRunId(null);
    sourceRef.current?.close();
    sourceRef.current = null;

    if (validate().length > 0) {
      setNotice("Fix the validation issues before running.");
      return;
    }
    const parsed = validateWorkflowGraph(graph);
    if (!parsed.ok) {
      setNotice("The graph is not valid.");
      return;
    }

    let runInput: unknown;
    try {
      runInput = JSON.parse(input || "{}");
    } catch {
      setNotice("Input must be valid JSON.");
      return;
    }
    if (typeof runInput !== "object" || runInput === null || Array.isArray(runInput)) {
      setNotice("Input must be a JSON object.");
      return;
    }

    let response: Response;
    try {
      response = await fetch(`${API_BASE}/api/v1/runs`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          graph: parsed.graph,
          input: runInput,
          approvals: approvals
            .split(",")
            .map((item) => item.trim())
            .filter(Boolean),
        }),
      });
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
      return;
    }

    const body: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = (body as { detail?: { message?: string } } | null)?.detail;
      setNotice(detail?.message ?? `Request failed with HTTP ${response.status}.`);
      return;
    }
    const id = String((body as { runId?: string } | null)?.runId ?? "");
    if (!id) {
      setNotice("The API did not return a run id.");
      return;
    }
    setRunId(id);

    const startSse = () => {
      const source = new EventSource(`${API_BASE}/api/v1/runs/${id}/events`);
      sourceRef.current = source;
      source.onmessage = (message) => {
        const event = parseRunEvent(message.data);
        if (!event) return;
        setState((previous) => reduceChatEvent(previous, event));
        if (event.type === "done") {
          source.close();
          sourceRef.current = null;
        }
      };
      source.onerror = () => {
        if (sourceRef.current === source) {
          setNotice("Connection lost. The browser will retry from the last event it received.");
        }
      };
    };

    if (typeof WebSocket !== "undefined") {
      const wsBase = API_BASE.replace(/^http:/, "ws:").replace(/^https:/, "wss:");
      let receivedAny = false;
      const ws = new WebSocket(`${wsBase}/api/v1/runs/${id}/ws`);
      sourceRef.current = ws;
      ws.onmessage = (message) => {
        receivedAny = true;
        const event = parseRunEvent(message.data);
        if (!event) return;
        setState((previous) => reduceChatEvent(previous, event));
        if (event.type === "done") {
          ws.close();
          sourceRef.current = null;
        }
      };
      ws.onerror = () => {
        if (!receivedAny) {
          ws.close();
          startSse();
        }
      };
    } else {
      startSse();
    }
  }, [approvals, graph, input, validate]);

  const cancel = useCallback(async () => {
    if (!runId) return;
    try {
      await fetch(`${API_BASE}/api/v1/runs/${runId}/cancel`, { method: "POST" });
      setNotice("Cancellation requested.");
    } catch {
      setNotice("Could not reach the API to cancel the run.");
    }
  }, [runId]);

  const busy = state.status === "running";

  return (
    <section className="rounded-xl border border-border bg-card/60 p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium">Test run</h2>
        <span className={`rounded-full px-2 py-0.5 text-[10px] ${statusStyles[state.status]}`}>
          {state.status}
        </span>
      </div>
      <p className="mt-1 text-[11px] text-muted-foreground">
        Runs in the worker with the mock provider. Only executable node types are accepted.
      </p>

      <label className="mt-3 block text-[11px] text-muted-foreground" htmlFor="run-input">
        Run input (JSON)
      </label>
      <textarea
        id="run-input"
        value={input}
        rows={3}
        onChange={(event) => setInput(event.target.value)}
        className="mt-1 w-full rounded-md border border-border bg-background p-2 font-mono text-[11px] outline-none focus:border-primary"
      />

      <label className="mt-2 block text-[11px] text-muted-foreground" htmlFor="run-approvals">
        Approved tools (comma separated)
      </label>
      <input
        id="run-approvals"
        value={approvals}
        onChange={(event) => setApprovals(event.target.value)}
        placeholder="code.execute, slack.post_message"
        className="mt-1 w-full rounded-md border border-border bg-background p-2 font-mono text-[11px] outline-none focus:border-primary"
      />

      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={run}
          disabled={busy}
          className="rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-50"
        >
          {busy ? "Running..." : "Run"}
        </button>
        <button
          type="button"
          onClick={() => validate()}
          className="rounded-md border border-border px-3 py-1.5 text-xs hover:border-primary"
        >
          Validate
        </button>
        <button
          type="button"
          onClick={cancel}
          disabled={!busy}
          className="rounded-md border border-border px-3 py-1.5 text-xs hover:border-primary disabled:opacity-50"
        >
          Cancel
        </button>
      </div>

      {notice ? <p className="mt-2 text-[11px] text-amber-200">{notice}</p> : null}

      {issues.length > 0 ? (
        <ul className="mt-2 space-y-1 text-[11px] text-red-300" data-testid="builder-issues">
          {issues.map((issue, index) => (
            <li key={`${issue.code}-${index}`}>
              <span className="font-mono">{issue.code}</span> {issue.message}
            </li>
          ))}
        </ul>
      ) : null}

      {state.error ? (
        <p role="alert" className="mt-2 rounded-md bg-red-500/10 p-2 text-[11px] text-red-200">
          {state.error}
        </p>
      ) : null}

      <div className="mt-3 rounded-md border border-border bg-background/40 p-2">
        <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Answer</p>
        <p className="mt-1 whitespace-pre-wrap text-[11px]" data-testid="builder-answer">
          {state.answer || "No answer yet."}
        </p>
      </div>

      {state.steps.length > 0 ? (
        <ol className="mt-2 space-y-1 text-[11px]" data-testid="builder-timeline">
          {state.steps.map((step, index) => (
            <li key={`${step.nodeId}-${index}`} className="flex gap-2">
              <span
                aria-hidden
                className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                  step.status === "ok" ? "bg-emerald-400" : "bg-red-400"
                }`}
              />
              <span className="font-mono text-muted-foreground">{step.nodeType}</span>
              <span className="text-muted-foreground/80">{step.summary}</span>
              <span className="ml-auto text-muted-foreground/60">{step.durationMs} ms</span>
            </li>
          ))}
        </ol>
      ) : null}

      {runId ? (
        <p className="mt-2 break-all font-mono text-[10px] text-muted-foreground">run {runId}</p>
      ) : null}
    </section>
  );
}
