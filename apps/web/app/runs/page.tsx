"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface RunSummary {
  runId: string;
  status: string;
  provider: string | null;
  model: string | null;
  workflowId: string | null;
  versionId: string | null;
  durationMs: number | null;
  usageAvailable: boolean;
  totalTokens: number | null;
  costUsd: number | null;
  costStatus: string;
  createdAt: string;
  finishedAt: string | null;
}

interface RunStep {
  seq: number;
  nodeId: string;
  nodeType: string;
  status: string;
  startedAt: string | null;
  durationMs: number;
  summary: string;
  errorCode: string | null;
}

interface RunToolCall {
  seq: number;
  toolName: string;
  status: string;
  durationMs: number;
}

interface RunEvent {
  seq: number;
  type: string;
  at: string | null;
  payload: Record<string, unknown>;
}

interface RunTrace {
  run: RunSummary;
  input: Record<string, unknown>;
  output: unknown;
  error: unknown;
  steps: RunStep[];
  toolCalls: RunToolCall[];
  events: RunEvent[];
}

const card = "rounded-xl border border-border bg-card/60 p-4";
const button =
  "rounded-md border border-border px-2.5 py-1 text-[11px] hover:border-primary disabled:opacity-40";
const input =
  "rounded-md border border-border bg-background px-2 py-1 text-xs outline-none focus:border-primary";

function pretty(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

export default function RunsPage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [trace, setTrace] = useState<RunTrace | null>(null);
  const [workflowId, setWorkflowId] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setMessage(null);
    const query = workflowId.trim() ? `?workflowId=${encodeURIComponent(workflowId.trim())}` : "";
    try {
      const response = await fetch(`${API_BASE}/api/v1/runs${query}`);
      const body = (await response.json().catch(() => null)) as
        | RunSummary[]
        | { detail?: { message?: string } }
        | null;
      if (!response.ok) {
        setMessage((body as { detail?: { message?: string } } | null)?.detail?.message ?? `HTTP ${response.status}`);
        return;
      }
      setRuns(body as RunSummary[]);
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function select(runId: string) {
    try {
      const response = await fetch(`${API_BASE}/api/v1/runs/${runId}/trace`);
      if (!response.ok) {
        setMessage(`Trace unavailable (HTTP ${response.status}).`);
        return;
      }
      setTrace((await response.json()) as RunTrace);
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }

  const slowest = trace ? Math.max(1, ...trace.steps.map((step) => step.durationMs)) : 1;

  return (
    <main className="container max-w-6xl py-10">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Run history</h1>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <Link href="/builder" className="hover:text-foreground">
            Builder
          </Link>
          <Link href="/workflows" className="hover:text-foreground">
            Workflows
          </Link>
        </div>
      </header>

      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        The worker writes each finished run to Postgres, parsed from the same events the UI
        streamed. Duration comes from event timestamps. Token and cost values are shown only when
        the provider reported them; the mock provider reports nothing, so they stay unavailable.
      </p>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <input
          value={workflowId}
          onChange={(event) => setWorkflowId(event.target.value)}
          placeholder="filter by workflow id"
          className={`${input} min-w-[260px]`}
        />
        <button type="button" className={button} onClick={() => void load()}>
          Refresh
        </button>
      </div>

      {message ? <p className="mt-3 text-xs text-amber-200">{message}</p> : null}

      <div className="mt-4 grid gap-4 lg:grid-cols-[340px_1fr]">
        <section className={card}>
          <h2 className="text-xs font-medium text-muted-foreground">Runs</h2>
          <ul className="mt-3 space-y-1">
            {runs.length === 0 ? (
              <li className="text-[11px] text-muted-foreground">
                No runs recorded yet. Run a workflow from the builder, chat or workflows page.
              </li>
            ) : null}
            {runs.map((run) => (
              <li key={run.runId}>
                <button
                  type="button"
                  onClick={() => void select(run.runId)}
                  className={`w-full rounded-md px-2 py-1.5 text-left text-xs ${
                    trace?.run.runId === run.runId ? "bg-secondary" : "hover:bg-secondary/50"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <span
                      className={
                        run.status === "succeeded"
                          ? "text-emerald-300"
                          : run.status === "failed"
                            ? "text-red-300"
                            : "text-muted-foreground"
                      }
                    >
                      {run.status}
                    </span>
                    <span className="text-muted-foreground">
                      {new Date(run.createdAt).toLocaleTimeString()}
                    </span>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {run.durationMs === null ? "duration unknown" : `${run.durationMs} ms`}
                    </span>
                  </span>
                  <span className="mt-0.5 block font-mono text-[10px] text-muted-foreground">
                    {run.runId.slice(0, 12)} · {run.provider ?? "provider unknown"} ·{" "}
                    {run.usageAvailable ? `${run.totalTokens ?? 0} tokens` : "usage unavailable"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>

        <section className="space-y-4">
          {!trace ? (
            <p className={`${card} text-xs text-muted-foreground`}>
              Select a run to see its timeline, tool calls and persisted events.
            </p>
          ) : (
            <>
              <div className={card}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-sm font-medium">{trace.run.status}</h2>
                  <span className="text-[11px] text-muted-foreground">
                    {trace.run.durationMs === null
                      ? "duration unknown"
                      : `${trace.run.durationMs} ms`}
                  </span>
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    {trace.run.usageAvailable
                      ? `${trace.run.totalTokens ?? 0} tokens`
                      : "tokens unavailable"}
                    {" · "}
                    {trace.run.costStatus === "unavailable"
                      ? "cost unavailable"
                      : `$${trace.run.costUsd ?? 0}`}
                  </span>
                </div>
                <p className="mt-1 font-mono text-[10px] text-muted-foreground">
                  {trace.run.runId}
                  {trace.run.versionId ? ` · version ${trace.run.versionId.slice(0, 8)}` : ""}
                </p>
                <div className="mt-3 grid gap-2 text-[11px] sm:grid-cols-2">
                  <div>
                    <span className="text-muted-foreground">input</span>
                    <pre className="mt-1 max-h-32 overflow-auto rounded border border-border/60 p-2 font-mono text-[10px]">
                      {pretty(trace.input)}
                    </pre>
                  </div>
                  <div>
                    <span className="text-muted-foreground">
                      {trace.error ? "error" : "output"}
                    </span>
                    <pre className="mt-1 max-h-32 overflow-auto rounded border border-border/60 p-2 font-mono text-[10px]">
                      {pretty(trace.error ?? trace.output)}
                    </pre>
                  </div>
                </div>
              </div>

              <div className={card}>
                <h3 className="text-xs font-medium text-muted-foreground">Node timeline</h3>
                <ol className="mt-2 space-y-1">
                  {trace.steps.map((step) => (
                    <li
                      key={step.seq}
                      className="rounded-md border border-border/60 px-2 py-1.5 text-[11px]"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono">{step.nodeId}</span>
                        <span className="text-muted-foreground">{step.nodeType}</span>
                        <span
                          className={
                            step.status === "ok" ? "text-emerald-300" : "text-red-300"
                          }
                        >
                          {step.status}
                        </span>
                        <span className="ml-auto text-muted-foreground">
                          {step.durationMs} ms
                        </span>
                      </div>
                      <div className="mt-1 h-1 rounded bg-secondary">
                        <div
                          className="h-1 rounded bg-primary"
                          style={{
                            width: `${Math.max(2, (step.durationMs / slowest) * 100)}%`,
                          }}
                        />
                      </div>
                      {step.summary ? (
                        <p className="mt-1 text-[10px] text-muted-foreground">{step.summary}</p>
                      ) : null}
                      {step.errorCode ? (
                        <p className="mt-1 text-[10px] text-red-300">{step.errorCode}</p>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </div>

              <div className={card}>
                <h3 className="text-xs font-medium text-muted-foreground">Tool calls</h3>
                {trace.toolCalls.length === 0 ? (
                  <p className="mt-2 text-[11px] text-muted-foreground">No tool calls.</p>
                ) : (
                  <ul className="mt-2 space-y-1">
                    {trace.toolCalls.map((call) => (
                      <li
                        key={call.seq}
                        className="flex items-center gap-2 rounded-md border border-border/60 px-2 py-1 text-[11px]"
                      >
                        <span className="font-mono">{call.toolName}</span>
                        <span
                          className={call.status === "ok" ? "text-emerald-300" : "text-red-300"}
                        >
                          {call.status}
                        </span>
                        <span className="ml-auto text-muted-foreground">{call.durationMs} ms</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className={card}>
                <h3 className="text-xs font-medium text-muted-foreground">
                  Persisted events ({trace.events.length})
                </h3>
                <ul className="mt-2 space-y-1">
                  {trace.events.map((event) => (
                    <li key={event.seq} className="text-[11px]">
                      <details>
                        <summary className="cursor-pointer text-muted-foreground">
                          <span className="font-mono text-foreground">{event.type}</span>
                          {" · "}
                          {event.at ? new Date(event.at).toLocaleTimeString() : "no timestamp"}
                        </summary>
                        <pre className="mt-1 max-h-40 overflow-auto rounded border border-border/60 p-2 font-mono text-[10px]">
                          {pretty(event.payload)}
                        </pre>
                      </details>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          )}
        </section>
      </div>
    </main>
  );
}
