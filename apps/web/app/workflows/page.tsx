"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface WorkflowSummary {
  id: string;
  name: string;
  publishedVersion: number | null;
  versionCount: number;
  updatedAt: string;
}

interface VersionSummary {
  version: number;
  createdAt: string;
  nodeCount: number;
}

interface WorkflowDetail extends WorkflowSummary {
  versions: VersionSummary[];
}

interface GraphDiff {
  fromVersion: number;
  toVersion: number;
  nodesAdded: string[];
  nodesRemoved: string[];
  nodesChanged: { id: string; fields: string[] }[];
  edgesAdded: string[];
  edgesRemoved: string[];
  settingsChanged: { key: string; before: unknown; after: unknown }[];
}

interface RunStatus {
  runId: string;
  status: string;
  output: unknown;
  error: { code: string; message: string } | null;
}

const card = "rounded-xl border border-border bg-card/60 p-4";
const button =
  "rounded-md border border-border px-2.5 py-1 text-[11px] hover:border-primary disabled:opacity-40";

function outputText(output: unknown): string {
  if (typeof output === "string") return output;
  if (output && typeof output === "object") {
    const record = output as Record<string, unknown>;
    for (const key of ["text", "answer", "output", "result"]) {
      const value = record[key];
      if (typeof value === "string") return value;
    }
  }
  return output === null || output === undefined ? "" : JSON.stringify(output);
}

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([]);
  const [selected, setSelected] = useState<WorkflowDetail | null>(null);
  const [diff, setDiff] = useState<GraphDiff | null>(null);
  const [fromVersion, setFromVersion] = useState(1);
  const [toVersion, setToVersion] = useState(1);
  const [question, setQuestion] = useState("Where is order 1001?");
  const [run, setRun] = useState<RunStatus | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/v1/workflows`);
      if (!response.ok) throw new Error(String(response.status));
      setWorkflows((await response.json()) as WorkflowSummary[]);
    } catch {
      setMessage(`Could not load workflows from ${API_BASE}.`);
    }
  }, []);

  const select = useCallback(async (id: string) => {
    setDiff(null);
    setRun(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/workflows/${id}`);
      if (!response.ok) throw new Error(String(response.status));
      const detail = (await response.json()) as WorkflowDetail;
      setSelected(detail);
      const versions = detail.versions.map((item) => item.version);
      if (versions.length > 0) {
        setToVersion(versions[0]);
        setFromVersion(versions[versions.length - 1]);
      }
    } catch {
      setMessage(`Could not load workflow ${id.slice(0, 8)}.`);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function publish() {
    if (!selected) return;
    const response = await fetch(`${API_BASE}/api/v1/workflows/${selected.id}/publish`, {
      method: "POST",
    });
    const body = (await response.json().catch(() => null)) as
      | { version?: number; created?: boolean; detail?: { message?: string } }
      | null;
    if (!response.ok) {
      setMessage(body?.detail?.message ?? `Publish failed with HTTP ${response.status}.`);
      return;
    }
    setMessage(
      body?.created
        ? `Published version ${body?.version}.`
        : `Draft matches version ${body?.version}; no new version created.`,
    );
    await Promise.all([load(), select(selected.id)]);
  }

  async function rollback(version: number) {
    if (!selected) return;
    const response = await fetch(`${API_BASE}/api/v1/workflows/${selected.id}/rollback`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ version }),
    });
    if (!response.ok) {
      setMessage(`Rollback failed with HTTP ${response.status}.`);
      return;
    }
    setMessage(`Published version ${version} is live again.`);
    await Promise.all([load(), select(selected.id)]);
  }

  async function compare() {
    if (!selected) return;
    const response = await fetch(
      `${API_BASE}/api/v1/workflows/${selected.id}/versions/${fromVersion}/compare/${toVersion}`,
    );
    if (!response.ok) {
      setMessage(`Compare failed with HTTP ${response.status}.`);
      return;
    }
    setDiff((await response.json()) as GraphDiff);
  }

  async function runPublished() {
    if (!selected) return;
    setRun(null);
    const response = await fetch(`${API_BASE}/api/v1/runs`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ workflowId: selected.id, input: { question } }),
    });
    const body = (await response.json().catch(() => null)) as
      | { runId?: string; detail?: { message?: string } }
      | null;
    if (!response.ok || !body?.runId) {
      setMessage(body?.detail?.message ?? `Run failed with HTTP ${response.status}.`);
      return;
    }
    for (let attempt = 0; attempt < 30; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      const statusResponse = await fetch(`${API_BASE}/api/v1/runs/${body.runId}`);
      if (!statusResponse.ok) continue;
      const status = (await statusResponse.json()) as RunStatus;
      setRun(status);
      if (["succeeded", "failed", "cancelled"].includes(status.status)) return;
    }
  }

  async function remove() {
    if (!selected) return;
    const response = await fetch(`${API_BASE}/api/v1/workflows/${selected.id}`, {
      method: "DELETE",
    });
    if (!response.ok && response.status !== 404) {
      setMessage(`Delete failed with HTTP ${response.status}.`);
      return;
    }
    setSelected(null);
    setDiff(null);
    setMessage("Workflow deleted.");
    await load();
  }

  return (
    <main className="container max-w-5xl py-10">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Workflows</h1>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <Link href="/builder" className="hover:text-foreground">
            Builder
          </Link>
          <Link href="/api-keys" className="hover:text-foreground">
            API keys
          </Link>
          <Link href="/runs" className="hover:text-foreground">
            Run history
          </Link>
        </div>
      </header>

      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        Publishing snapshots the draft into an immutable version. Runs can pin a version id, and a
        rollback only moves the published pointer; it never rewrites history.
      </p>

      {message ? <p className="mt-3 text-xs text-amber-200">{message}</p> : null}

      <div className="mt-5 grid gap-4 lg:grid-cols-[280px_1fr]">
        <section className={card}>
          <h2 className="text-xs font-medium text-muted-foreground">Saved workflows</h2>
          <ul className="mt-3 space-y-1">
            {workflows.length === 0 ? (
              <li className="text-[11px] text-muted-foreground">
                None yet. Save a graph from the builder.
              </li>
            ) : null}
            {workflows.map((workflow) => (
              <li key={workflow.id}>
                <button
                  type="button"
                  onClick={() => void select(workflow.id)}
                  className={`w-full rounded-md px-2 py-1.5 text-left text-xs ${
                    selected?.id === workflow.id ? "bg-secondary" : "hover:bg-secondary/50"
                  }`}
                >
                  <span className="block truncate">{workflow.name}</span>
                  <span className="block text-[10px] text-muted-foreground">
                    {workflow.versionCount} versions ·{" "}
                    {workflow.publishedVersion
                      ? `published v${workflow.publishedVersion}`
                      : "unpublished"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>

        <section className="space-y-4">
          {!selected ? (
            <p className={`${card} text-xs text-muted-foreground`}>
              Select a workflow to publish, compare versions, roll back or run it.
            </p>
          ) : (
            <>
              <div className={card}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-sm font-medium">{selected.name}</h2>
                  <span className="text-[11px] text-muted-foreground">
                    {selected.publishedVersion
                      ? `published v${selected.publishedVersion}`
                      : "not published"}
                  </span>
                  <div className="ml-auto flex gap-2">
                    {selected.publishedVersion ? (
                      <Link className={button} href={`/chat?workflow=${selected.id}`}>
                        Open chat
                      </Link>
                    ) : null}
                    <button type="button" className={button} onClick={() => void publish()}>
                      Publish draft
                    </button>
                    <button type="button" className={button} onClick={() => void remove()}>
                      Delete
                    </button>
                  </div>
                </div>
                <p className="mt-2 font-mono text-[10px] text-muted-foreground">{selected.id}</p>

                <h3 className="mt-4 text-xs font-medium text-muted-foreground">Versions</h3>
                <ul className="mt-2 space-y-1">
                  {selected.versions.length === 0 ? (
                    <li className="text-[11px] text-muted-foreground">No versions published.</li>
                  ) : null}
                  {selected.versions.map((version) => (
                    <li
                      key={version.version}
                      className="flex flex-wrap items-center gap-2 rounded-md border border-border/60 px-2 py-1 text-[11px]"
                    >
                      <span className="font-mono">v{version.version}</span>
                      <span className="text-muted-foreground">
                        {version.nodeCount} nodes ·{" "}
                        {new Date(version.createdAt).toLocaleString()}
                      </span>
                      {selected.publishedVersion === version.version ? (
                        <span className="text-emerald-300">live</span>
                      ) : (
                        <button
                          type="button"
                          className="ml-auto text-[10px] text-muted-foreground hover:text-foreground"
                          onClick={() => void rollback(version.version)}
                        >
                          Roll back to this
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </div>

              <div className={card}>
                <h3 className="text-xs font-medium text-muted-foreground">Compare versions</h3>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                  <label className="flex items-center gap-1">
                    from
                    <input
                      type="number"
                      min={1}
                      value={fromVersion}
                      onChange={(event) => setFromVersion(Number(event.target.value))}
                      className="w-16 rounded border border-border bg-background px-2 py-1"
                    />
                  </label>
                  <label className="flex items-center gap-1">
                    to
                    <input
                      type="number"
                      min={1}
                      value={toVersion}
                      onChange={(event) => setToVersion(Number(event.target.value))}
                      className="w-16 rounded border border-border bg-background px-2 py-1"
                    />
                  </label>
                  <button type="button" className={button} onClick={() => void compare()}>
                    Compare
                  </button>
                </div>
                {diff ? (
                  <dl className="mt-3 grid gap-1 text-[11px]" data-testid="version-diff">
                    <div>nodes added: {diff.nodesAdded.join(", ") || "none"}</div>
                    <div>nodes removed: {diff.nodesRemoved.join(", ") || "none"}</div>
                    <div>
                      nodes changed:{" "}
                      {diff.nodesChanged
                        .map((item) => `${item.id} (${item.fields.join("/")})`)
                        .join(", ") || "none"}
                    </div>
                    <div>edges added: {diff.edgesAdded.join(", ") || "none"}</div>
                    <div>edges removed: {diff.edgesRemoved.join(", ") || "none"}</div>
                    <div>
                      settings:{" "}
                      {diff.settingsChanged.map((item) => item.key).join(", ") || "none"}
                    </div>
                  </dl>
                ) : null}
              </div>

              <div className={card}>
                <h3 className="text-xs font-medium text-muted-foreground">Run published version</h3>
                <div className="mt-2 flex flex-wrap gap-2">
                  <input
                    value={question}
                    onChange={(event) => setQuestion(event.target.value)}
                    className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1 text-xs"
                  />
                  <button
                    type="button"
                    className={button}
                    onClick={() => void runPublished()}
                    disabled={!selected.publishedVersion}
                  >
                    Run
                  </button>
                </div>
                {run ? (
                  <p className="mt-3 text-[11px]" data-testid="workflow-run">
                    <span className="font-mono text-muted-foreground">{run.status}</span> ·{" "}
                    {run.error?.message ?? (outputText(run.output) || "(no output)")}
                  </p>
                ) : null}
              </div>
            </>
          )}
        </section>
      </div>
    </main>
  );
}
