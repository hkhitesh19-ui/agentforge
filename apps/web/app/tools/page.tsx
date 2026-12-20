"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { exampleInput, parseToolInput } from "@/lib/tool-input";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface ToolInfo {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
  safety: string;
  consequential: boolean;
}

interface ToolOutcome {
  ok: boolean;
  result?: unknown;
  error?: { code: string; message: string };
}

function ToolCard({ tool }: { tool: ToolInfo }) {
  const [input, setInput] = useState(() => JSON.stringify(exampleInput(tool.name), null, 2));
  const [outcome, setOutcome] = useState<ToolOutcome | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [approved, setApproved] = useState(false);

  const run = useCallback(async () => {
    setNotice(null);
    setOutcome(null);
    const parsed = parseToolInput(input);
    if (!parsed.ok) {
      setNotice(parsed.error);
      return;
    }
    setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/api/v1/tools/${tool.name}/test`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ input: parsed.value, approved }),
      });
      if (!response.ok) {
        setNotice(`Request failed with HTTP ${response.status}.`);
        return;
      }
      setOutcome((await response.json()) as ToolOutcome);
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    } finally {
      setBusy(false);
    }
  }, [approved, input, tool.name]);

  return (
    <article className="rounded-xl border border-border bg-card/60 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-mono text-sm">{tool.name}</h2>
        <span className="rounded bg-secondary px-2 py-0.5 text-[10px] text-muted-foreground">
          tool
        </span>
        {tool.consequential ? (
          <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-200">
            needs approval
          </span>
        ) : null}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{tool.description}</p>
      <p className="mt-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-2 text-[11px] text-emerald-200">
        {tool.safety}
      </p>

      <details className="mt-2">
        <summary className="cursor-pointer text-[11px] text-muted-foreground">
          Input schema
        </summary>
        <pre className="mt-1 max-h-52 overflow-auto rounded-md bg-background/60 p-2 font-mono text-[10px]">
          {JSON.stringify(tool.inputSchema, null, 2)}
        </pre>
      </details>

      <label className="mt-3 block text-[11px] text-muted-foreground" htmlFor={`input-${tool.name}`}>
        Arguments (JSON)
      </label>
      <textarea
        id={`input-${tool.name}`}
        value={input}
        rows={4}
        onChange={(event) => setInput(event.target.value)}
        className="mt-1 w-full rounded-md border border-border bg-background p-2 font-mono text-[11px] outline-none focus:border-primary"
      />
      {tool.consequential ? (
        <label className="mt-2 flex items-center gap-2 text-[11px] text-amber-200">
          <input
            type="checkbox"
            checked={approved}
            onChange={(event) => setApproved(event.target.checked)}
          />
          I approve this external action
        </label>
      ) : null}
      <button
        type="button"
        onClick={run}
        disabled={busy || (tool.consequential && !approved)}
        className="mt-2 rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-50"
      >
        {busy ? "Running..." : "Test tool"}
      </button>

      {notice ? <p className="mt-2 text-[11px] text-amber-200">{notice}</p> : null}

      {outcome ? (
        <div className="mt-2 rounded-md border border-border bg-background/40 p-2">
          <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
            {outcome.ok ? "Result" : "Rejected"}
          </p>
          {outcome.error ? (
            <p className="mt-1 text-[11px] text-red-300">
              <span className="font-mono">{outcome.error.code}</span> {outcome.error.message}
            </p>
          ) : null}
          <pre className="mt-1 max-h-60 overflow-auto font-mono text-[10px]">
            {JSON.stringify(outcome.result ?? null, null, 2)}
          </pre>
        </div>
      ) : null}
    </article>
  );
}

export default function ToolsPage() {
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const response = await fetch(`${API_BASE}/api/v1/tools`);
        if (!response.ok) throw new Error(String(response.status));
        const body = (await response.json()) as ToolInfo[];
        if (!cancelled) setTools(body);
      } catch {
        if (!cancelled) setError(`Could not load tools from ${API_BASE}.`);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="container max-w-5xl py-10">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Tools</h1>
        <Link href="/builder" className="ml-auto text-xs text-muted-foreground hover:text-foreground">
          Builder
        </Link>
      </header>

      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        Every tool declares a JSON schema and the protections it applies. Testing runs through the
        same validation as the worker, so rejected inputs show the code the run would receive.
      </p>

      {error ? (
        <p role="alert" className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-200">
          {error}
        </p>
      ) : null}

      <section className="mt-6 grid gap-4 lg:grid-cols-2">
        {tools.map((tool) => (
          <ToolCard key={tool.name} tool={tool} />
        ))}
      </section>
    </main>
  );
}
