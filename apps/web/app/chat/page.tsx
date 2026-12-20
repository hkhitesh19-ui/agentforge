"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  initialChatState,
  parseRunEvent,
  reduceChatEvent,
  type ChatState,
} from "@/lib/chat-events";
import { chatWorkflow } from "@/lib/chat-workflow";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

const statusStyles: Record<ChatState["status"], string> = {
  idle: "bg-secondary text-muted-foreground",
  running: "bg-blue-500/15 text-blue-300",
  succeeded: "bg-emerald-500/15 text-emerald-300",
  failed: "bg-red-500/15 text-red-300",
  cancelled: "bg-amber-500/15 text-amber-300",
};

interface TranscriptMessage {
  role: "user" | "assistant";
  content: string;
}

interface SessionDetail {
  id: string;
  title: string;
  messages: TranscriptMessage[];
}

export default function ChatPage() {
  const [question, setQuestion] = useState("Where is my order 1001?");
  const [state, setState] = useState<ChatState>(initialChatState);
  const [runId, setRunId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [session, setSession] = useState<SessionDetail | null>(null);
  const [workflowId, setWorkflowId] = useState<string | null>(null);
  const [provider, setProvider] = useState<"mock" | "openai" | "anthropic">("mock");
  const [model, setModel] = useState("gemini-flash-lite-latest");
  const sourceRef = useRef<EventSource | null>(null);

  const loadSession = useCallback(async (sessionId: string) => {
    try {
      const response = await fetch(`${API_BASE}/api/v1/sessions/${sessionId}`);
      if (!response.ok) {
        setNotice(`Could not load session (HTTP ${response.status}).`);
        return;
      }
      setSession((await response.json()) as SessionDetail);
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const sessionId = params.get("session");
    setWorkflowId(params.get("workflow"));
    if (sessionId) {
      void loadSession(sessionId);
    }
    return () => {
      sourceRef.current?.close();
      sourceRef.current = null;
    };
  }, [loadSession]);

  const start = useCallback(async () => {
    sourceRef.current?.close();
    sourceRef.current = null;
    setState(initialChatState);
    setNotice(null);
    setRunId(null);

    let response: Response;
    try {
      response = await fetch(`${API_BASE}/api/v1/runs`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          ...(workflowId ? { workflowId } : { graph: chatWorkflow }),
          input: { question },
          provider,
          ...(provider !== "mock" && model.trim() ? { model: model.trim() } : {}),
          ...(session ? { sessionId: session.id } : {}),
        }),
      });
    } catch {
      setState((previous) => ({
        ...previous,
        status: "failed",
        error: `Could not reach the API at ${API_BASE}. Is it running?`,
      }));
      return;
    }

    const body: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = (body as { detail?: { message?: string } } | null)?.detail;
      setState((previous) => ({
        ...previous,
        status: "failed",
        error: detail?.message ?? `Request failed with HTTP ${response.status}`,
      }));
      return;
    }

    const id = String((body as { runId?: string } | null)?.runId ?? "");
    if (!id) {
      setState((previous) => ({
        ...previous,
        status: "failed",
        error: "The API did not return a run id.",
      }));
      return;
    }
    setRunId(id);

    const source = new EventSource(`${API_BASE}/api/v1/runs/${id}/events`);
    sourceRef.current = source;
    source.onmessage = (message) => {
      const event = parseRunEvent(message.data);
      if (!event) return;
      setState((previous) => reduceChatEvent(previous, event));
      if (event.type === "done") {
        source.close();
        sourceRef.current = null;
        if (session) {
          void loadSession(session.id);
        }
      }
    };
    source.onerror = () => {
      if (sourceRef.current === source) {
        setNotice("Connection lost. The browser will retry from the last event it received.");
      }
    };
  }, [loadSession, model, provider, question, session, workflowId]);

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
    <main className="container max-w-4xl py-12">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-6">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Chat test run</h1>
        <Link href="/sessions" className="text-xs text-muted-foreground hover:text-foreground">
          Sessions
        </Link>
        <span
          className={`ml-auto rounded-full px-3 py-1 text-xs ${statusStyles[state.status]}`}
          data-testid="run-status"
        >
          {state.status}
        </span>
      </header>

      <p className="mt-4 rounded-lg border border-border bg-card/60 p-3 text-xs leading-relaxed text-muted-foreground">
        This page runs the workflow in the worker and streams typed events over SSE. Select{" "}
        <code>mock</code> for deterministic CI runs or <code>openai</code> / <code>anthropic</code>{" "}
        for live model output. Prompts and tool arguments never appear in the stream.
      </p>

      <section className="mt-4 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card/60 p-3 text-xs">
        <label htmlFor="provider" className="font-medium text-muted-foreground">
          Provider
        </label>
        <select
          id="provider"
          data-testid="provider-select"
          value={provider}
          onChange={(event) => {
            const next = event.target.value as "mock" | "openai" | "anthropic";
            setProvider(next);
            if (next === "anthropic" && model === "gemini-flash-lite-latest") {
              setModel("claude-3-5-haiku-latest");
            } else if (next === "openai" && model === "claude-3-5-haiku-latest") {
              setModel("gemini-flash-lite-latest");
            }
          }}
          className="rounded border border-border bg-background px-2.5 py-1 text-xs text-foreground"
        >
          <option value="mock">Mock (deterministic)</option>
          <option value="openai">OpenAI-compatible (Live)</option>
          <option value="anthropic">Anthropic (Live)</option>
        </select>
        {provider !== "mock" ? (
          <>
            <label htmlFor="model" className="font-medium text-muted-foreground">
              Model
            </label>
            <input
              id="model"
              data-testid="model-input"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              className="w-48 rounded border border-border bg-background px-2.5 py-1 text-xs text-foreground"
            />
          </>
        ) : null}
      </section>

      {session ? (
        <section className="mt-4 rounded-lg border border-border bg-card/60 p-3">
          <p className="text-xs text-muted-foreground">
            Session: <span className="text-foreground">{session.title}</span> ·{" "}
            {session.messages.length} stored messages
          </p>
          {session.messages.length > 0 ? (
            <ol className="mt-2 max-h-48 space-y-2 overflow-auto text-xs">
              {session.messages.map((message, index) => (
                <li key={`${message.role}-${index}`}>
                  <span className="font-mono text-muted-foreground">{message.role}: </span>
                  <span>{message.content}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mt-2 text-[11px] text-muted-foreground">
              No stored turns yet. Send a question to start the transcript.
            </p>
          )}
        </section>
      ) : null}

      <section className="mt-6 rounded-xl border border-border bg-card/60 p-5">
        <label htmlFor="question" className="text-sm font-medium">
          Your question
        </label>
        <textarea
          id="question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={3}
          className="mt-2 w-full resize-none rounded-lg border border-border bg-background p-3 text-sm outline-none focus:border-primary"
        />
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={start} disabled={busy || question.trim().length === 0}>
            {busy ? "Running..." : "Send"}
          </Button>
          <Button variant="secondary" onClick={cancel} disabled={!busy}>
            Cancel run
          </Button>
        </div>
        {runId ? (
          <p className="mt-3 font-mono text-xs text-muted-foreground">run {runId}</p>
        ) : null}
      </section>

      {notice ? (
        <p className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          {notice}
        </p>
      ) : null}

      {state.error ? (
        <p
          role="alert"
          className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200"
        >
          {state.error}
        </p>
      ) : null}

      <section className="mt-6 grid gap-4 lg:grid-cols-2">
        <article className="rounded-xl border border-border bg-card/60 p-5">
          <h2 className="text-sm font-medium">Answer</h2>
          <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed" data-testid="answer">
            {state.answer ||
              (busy ? "Waiting for the model..." : "No answer yet. Send a question to start.")}
          </p>
        </article>

        <article className="rounded-xl border border-border bg-card/60 p-5">
          <h2 className="text-sm font-medium">Timeline</h2>
          {state.steps.length === 0 ? (
            <p className="mt-3 text-xs text-muted-foreground">Node transitions will appear here.</p>
          ) : (
            <ol className="mt-3 space-y-2 text-xs" data-testid="timeline">
              {state.steps.map((step, index) => (
                <li key={`${step.nodeId}-${index}`} className="flex items-start gap-2">
                  <span
                    aria-hidden
                    className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                      step.status === "ok" ? "bg-emerald-400" : "bg-red-400"
                    }`}
                  />
                  <span className="font-mono text-muted-foreground">{step.nodeType}</span>
                  <span className="text-muted-foreground/80">{step.summary}</span>
                  <span className="ml-auto shrink-0 text-muted-foreground/60">
                    {step.durationMs} ms
                  </span>
                </li>
              ))}
            </ol>
          )}

          {state.toolCalls.length > 0 ? (
            <div className="mt-4 border-t border-border pt-3">
              <h3 className="text-xs font-medium text-muted-foreground">Tool activity</h3>
              <ul className="mt-2 space-y-1 text-xs">
                {state.toolCalls.map((call, index) => (
                  <li key={`${call.toolName}-${index}`} className="flex gap-2">
                    <span className="font-mono">{call.toolName}</span>
                    <span className={call.status === "ok" ? "text-emerald-300" : "text-red-300"}>
                      {call.status}
                    </span>
                    <span className="ml-auto text-muted-foreground/60">{call.durationMs} ms</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </article>
      </section>
    </main>
  );
}
