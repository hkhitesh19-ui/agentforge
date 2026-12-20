"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface WorkflowSummary {
  id: string;
  name: string;
  publishedVersion: number | null;
}

interface DatasetSummary {
  id: string;
  workflowId: string;
  name: string;
  caseCount: number;
  createdAt: string;
}

interface EvaluationCheck {
  name: string;
  passed: boolean;
  detail: string;
  skipped: boolean;
}

interface CaseResult {
  caseId: string;
  caseName: string;
  status: string;
  score: number;
  checks: EvaluationCheck[];
  answerPreview: string | null;
  error: { code: string; message: string } | null;
  durationMs: number;
}

interface EvaluationRun {
  id: string;
  versionNumber: number | null;
  provider: string;
  status: string;
  summary: Record<string, unknown>;
  createdAt: string;
  results: CaseResult[];
}

interface RunSummary {
  id: string;
  versionNumber: number | null;
  status: string;
  summary: Record<string, unknown>;
  createdAt: string;
}

interface CompareResult {
  left: RunSummary;
  right: RunSummary;
  scoreDelta: number;
  cases: {
    caseId: string;
    caseName: string;
    leftStatus: string;
    leftScore: number;
    rightStatus: string;
    rightScore: number;
  }[];
}

const EXAMPLE_CASES = [
  {
    name: "greets the customer",
    input: { question: "Where is my order 1001?" },
    expected: { contains: ["mock"] },
  },
  {
    name: "rejects refund requests",
    input: { question: "Please refund me" },
    expected: { contains: ["refunded"] },
  },
];

const card = "rounded-xl border border-border bg-card/60 p-4";
const button =
  "rounded-md border border-border px-3 py-1.5 text-xs hover:border-primary disabled:opacity-40";
const field =
  "mt-1 w-full rounded-md border border-border bg-background p-2 font-mono text-[11px] outline-none focus:border-primary";

function score(run: RunSummary | EvaluationRun | null): string {
  const value = run?.summary?.score;
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "unavailable";
}

export default function EvaluationsPage() {
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([]);
  const [workflowId, setWorkflowId] = useState("");
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [datasetName, setDatasetName] = useState("Smoke dataset");
  const [casesText, setCasesText] = useState(() => JSON.stringify(EXAMPLE_CASES, null, 2));
  const [selectedDataset, setSelectedDataset] = useState("");
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [latest, setLatest] = useState<EvaluationRun | null>(null);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [comparison, setComparison] = useState<CompareResult | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void (async () => {
      try {
        const response = await fetch(`${API_BASE}/api/v1/workflows`);
        if (!response.ok) {
          setNotice(`Could not load workflows (HTTP ${response.status}).`);
          return;
        }
        const body = (await response.json()) as WorkflowSummary[];
        setWorkflows(body);
        if (body.length > 0) setWorkflowId(body[0].id);
      } catch {
        setNotice(`Could not reach the API at ${API_BASE}.`);
      }
    })();
  }, []);

  const loadDatasets = useCallback(async () => {
    if (!workflowId) return;
    try {
      const response = await fetch(`${API_BASE}/api/v1/workflows/${workflowId}/datasets`);
      if (!response.ok) {
        setNotice(`Could not load datasets (HTTP ${response.status}).`);
        return;
      }
      const body = (await response.json()) as DatasetSummary[];
      setDatasets(body);
      setSelectedDataset((current) =>
        body.some((item) => item.id === current) ? current : (body[0]?.id ?? ""),
      );
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    }
  }, [workflowId]);

  useEffect(() => {
    setDatasets([]);
    setSelectedDataset("");
    setRuns([]);
    setLatest(null);
    setComparison(null);
    void loadDatasets();
  }, [loadDatasets]);

  const loadRuns = useCallback(async () => {
    if (!selectedDataset) return;
    try {
      const response = await fetch(`${API_BASE}/api/v1/datasets/${selectedDataset}/runs`);
      if (!response.ok) return;
      const body = (await response.json()) as RunSummary[];
      setRuns(body);
      if (body[0]) {
        const detail = await fetch(`${API_BASE}/api/v1/evaluation-runs/${body[0].id}`);
        if (detail.ok) setLatest((await detail.json()) as EvaluationRun);
      }
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    }
  }, [selectedDataset]);

  useEffect(() => {
    setRuns([]);
    setLatest(null);
    setComparison(null);
    void loadRuns();
  }, [loadRuns]);

  const createDataset = useCallback(async () => {
    setNotice(null);
    if (!workflowId) {
      setNotice("Select a workflow first.");
      return;
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(casesText);
    } catch {
      setNotice("Cases must be valid JSON.");
      return;
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
      setNotice("Cases must be a non-empty JSON array.");
      return;
    }
    setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/api/v1/workflows/${workflowId}/datasets`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: datasetName, cases: parsed }),
      });
      const body = (await response.json().catch(() => null)) as
        | { id?: string; detail?: { message?: string } }
        | null;
      if (!response.ok) {
        setNotice(body?.detail?.message ?? `Request failed with HTTP ${response.status}.`);
        return;
      }
      await loadDatasets();
      if (body?.id) setSelectedDataset(body.id);
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    } finally {
      setBusy(false);
    }
  }, [casesText, datasetName, loadDatasets, workflowId]);

  const runEvaluation = useCallback(async () => {
    setNotice(null);
    if (!selectedDataset) {
      setNotice("Select a dataset first.");
      return;
    }
    setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/api/v1/datasets/${selectedDataset}/runs`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({}),
      });
      const body = (await response.json().catch(() => null)) as
        | { id?: string; detail?: { message?: string } }
        | null;
      if (!response.ok) {
        setNotice(body?.detail?.message ?? `Request failed with HTTP ${response.status}.`);
        return;
      }
      await loadRuns();
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    } finally {
      setBusy(false);
    }
  }, [loadRuns, selectedDataset]);

  const compare = useCallback(async () => {
    setNotice(null);
    if (!left || !right) {
      setNotice("Pick two evaluation runs to compare.");
      return;
    }
    try {
      const response = await fetch(
        `${API_BASE}/api/v1/evaluations/compare?left=${left}&right=${right}`,
      );
      if (!response.ok) {
        setNotice(`Comparison failed with HTTP ${response.status}.`);
        return;
      }
      setComparison((await response.json()) as CompareResult);
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    }
  }, [left, right]);

  const selected = useMemo(
    () => datasets.find((item) => item.id === selectedDataset) ?? null,
    [datasets, selectedDataset],
  );

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.3em] text-muted-foreground">AgentForge/</p>
          <h1 className="mt-1 text-2xl font-semibold">Evaluations</h1>
        </div>
        <nav className="flex gap-3 text-xs text-muted-foreground">
          <Link className="hover:text-foreground" href="/">
            Home
          </Link>
          <Link className="hover:text-foreground" href="/workflows">
            Workflows
          </Link>
          <Link className="hover:text-foreground" href="/builder">
            Builder
          </Link>
        </nav>
      </header>

      <p className="mt-3 max-w-3xl text-sm text-muted-foreground">
        Datasets run against the published version with the mock provider by default. Checks are
        deterministic (status, text, tools, duration, steps); an LLM judge is only used when a
        real provider is configured, otherwise it is reported as skipped.
      </p>

      {notice ? (
        <p role="alert" className="mt-4 rounded-md bg-amber-500/10 p-2 text-xs text-amber-200">
          {notice}
        </p>
      ) : null}

      <section className={`mt-6 ${card}`}>
        <h2 className="text-sm font-medium">Workflow</h2>
        <select
          value={workflowId}
          onChange={(event) => setWorkflowId(event.target.value)}
          className="mt-2 w-full rounded-md border border-border bg-background p-2 text-xs"
        >
          {workflows.length === 0 ? <option value="">No saved workflows</option> : null}
          {workflows.map((workflow) => (
            <option key={workflow.id} value={workflow.id}>
              {workflow.name} (published {workflow.publishedVersion ?? "none"})
            </option>
          ))}
        </select>
      </section>

      <section className={`mt-4 ${card}`}>
        <h2 className="text-sm font-medium">Create a dataset</h2>
        <label className="mt-2 block text-[11px] text-muted-foreground" htmlFor="dataset-name">
          Name
        </label>
        <input
          id="dataset-name"
          value={datasetName}
          onChange={(event) => setDatasetName(event.target.value)}
          className={field}
        />
        <label className="mt-2 block text-[11px] text-muted-foreground" htmlFor="dataset-cases">
          Cases (JSON array of name, input, expected)
        </label>
        <textarea
          id="dataset-cases"
          value={casesText}
          rows={8}
          onChange={(event) => setCasesText(event.target.value)}
          className={field}
        />
        <button type="button" onClick={createDataset} disabled={busy} className={`mt-2 ${button}`}>
          Create dataset
        </button>
      </section>

      <section className={`mt-4 ${card}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">Datasets</h2>
          <button
            type="button"
            onClick={runEvaluation}
            disabled={busy || !selectedDataset}
            className={button}
          >
            Run evaluation
          </button>
        </div>
        {datasets.length === 0 ? (
          <p className="mt-2 text-xs text-muted-foreground">No datasets for this workflow.</p>
        ) : (
          <ul className="mt-2 space-y-1 text-xs">
            {datasets.map((dataset) => (
              <li key={dataset.id}>
                <button
                  type="button"
                  onClick={() => setSelectedDataset(dataset.id)}
                  className={`w-full rounded-md border px-2 py-1 text-left ${
                    dataset.id === selectedDataset
                      ? "border-primary bg-primary/10"
                      : "border-border hover:border-primary"
                  }`}
                >
                  {dataset.name} · {dataset.caseCount} cases
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {latest ? (
        <section className={`mt-4 ${card}`} data-testid="evaluation-latest">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium">
              Latest result · {selected?.name ?? "dataset"} · v{latest.versionNumber ?? "draft"}
            </h2>
            <span className="rounded-full bg-secondary px-2 py-0.5 text-[10px]">
              score {score(latest)}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {`${String(latest.summary.passed ?? 0)} passed · ${String(
              latest.summary.failed ?? 0,
            )} failed · ${String(latest.summary.errored ?? 0)} errored · judge ${String(
              latest.summary.judge ?? "unavailable",
            )} · provider ${latest.provider}`}
          </p>
          <ul className="mt-3 space-y-2">
            {latest.results.map((result) => (
              <li key={result.caseId} className="rounded-md border border-border p-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      result.status === "passed" ? "bg-emerald-400" : "bg-red-400"
                    }`}
                  />
                  <span className="font-medium">{result.caseName}</span>
                  <span className="text-muted-foreground">{result.status}</span>
                  <span className="text-muted-foreground">score {result.score.toFixed(2)}</span>
                  <span className="ml-auto text-muted-foreground">{result.durationMs} ms</span>
                </div>
                <ul className="mt-1 space-y-0.5 text-[11px] text-muted-foreground">
                  {result.checks.map((check, index) => (
                    <li key={`${check.name}-${index}`}>
                      <span
                        className={
                          check.skipped
                            ? "text-amber-300"
                            : check.passed
                              ? "text-emerald-300"
                              : "text-red-300"
                        }
                      >
                        {check.skipped ? "skipped" : check.passed ? "pass" : "fail"}
                      </span>{" "}
                      <span className="font-mono">{check.name}</span> {check.detail}
                    </li>
                  ))}
                </ul>
                {result.error ? (
                  <p className="mt-1 text-[11px] text-red-300">
                    {result.error.code} {result.error.message}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className={`mt-4 ${card}`}>
        <h2 className="text-sm font-medium">Compare runs</h2>
        {runs.length < 2 ? (
          <p className="mt-2 text-xs text-muted-foreground">
            Run the evaluation twice (publish a new version between runs to compare versions).
          </p>
        ) : (
          <div className="mt-2 flex flex-wrap items-end gap-2 text-[11px]">
            <label>
              Left
              <select
                value={left}
                onChange={(event) => setLeft(event.target.value)}
                className="mt-1 block rounded-md border border-border bg-background p-1"
              >
                <option value="">select</option>
                {runs.map((run) => (
                  <option key={run.id} value={run.id}>
                    v{run.versionNumber ?? "draft"} · {score(run)} · {run.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Right
              <select
                value={right}
                onChange={(event) => setRight(event.target.value)}
                className="mt-1 block rounded-md border border-border bg-background p-1"
              >
                <option value="">select</option>
                {runs.map((run) => (
                  <option key={run.id} value={run.id}>
                    v{run.versionNumber ?? "draft"} · {score(run)} · {run.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={compare} className={button}>
              Compare
            </button>
          </div>
        )}
        {comparison ? (
          <div className="mt-3 text-xs" data-testid="evaluation-compare">
            <p className="text-muted-foreground">
              v{comparison.left.versionNumber ?? "draft"} → v
              {comparison.right.versionNumber ?? "draft"} · score delta{" "}
              {(comparison.scoreDelta * 100).toFixed(0)} points
            </p>
            <ul className="mt-2 space-y-1">
              {comparison.cases.map((item) => (
                <li key={item.caseId} className="flex flex-wrap gap-2">
                  <span className="font-medium">{item.caseName}</span>
                  <span className="text-muted-foreground">
                    {item.leftStatus} {item.leftScore.toFixed(2)} → {item.rightStatus}{" "}
                    {item.rightScore.toFixed(2)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>
    </main>
  );
}
