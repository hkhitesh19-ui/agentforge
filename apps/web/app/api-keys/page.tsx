"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface ApiKeySummary {
  id: string;
  name: string;
  prefix: string;
  createdAt: string;
  revokedAt: string | null;
  lastUsedAt: string | null;
}

interface CreatedKey {
  id: string;
  key: string;
  prefix: string;
}

const card = "rounded-xl border border-border bg-card/60 p-4";
const button =
  "rounded-md border border-border px-2.5 py-1 text-[11px] hover:border-primary disabled:opacity-40";
const input =
  "rounded-md border border-border bg-background px-2 py-1 text-xs outline-none focus:border-primary";

export default function ApiKeysPage() {
  const [adminToken, setAdminToken] = useState("");
  const [name, setName] = useState("Demo integration");
  const [keys, setKeys] = useState<ApiKeySummary[]>([]);
  const [created, setCreated] = useState<CreatedKey | null>(null);
  const [workflowId, setWorkflowId] = useState("");
  const [question, setQuestion] = useState("Where is order 1001?");
  const [invokeKey, setInvokeKey] = useState("");
  const [runResult, setRunResult] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setMessage(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/api-keys`, {
        headers: { "X-Admin-Token": adminToken },
      });
      const body = (await response.json().catch(() => null)) as
        | ApiKeySummary[]
        | { detail?: { code?: string; message?: string } }
        | null;
      if (!response.ok) {
        const detail = (body as { detail?: { code?: string; message?: string } } | null)?.detail;
        setMessage(
          detail?.code === "ADMIN_TOKEN_NOT_CONFIGURED"
            ? "Set ADMIN_TOKEN in the API environment to enable key management."
            : (detail?.message ?? `HTTP ${response.status}`),
        );
        return;
      }
      setKeys(body as ApiKeySummary[]);
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }, [adminToken]);

  async function create() {
    setCreated(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/api-keys`, {
        method: "POST",
        headers: { "content-type": "application/json", "X-Admin-Token": adminToken },
        body: JSON.stringify({ name }),
      });
      const body = (await response.json().catch(() => null)) as
        | { id?: string; key?: string; prefix?: string; detail?: { message?: string } }
        | null;
      if (!response.ok || !body?.key) {
        setMessage(body?.detail?.message ?? `Create failed with HTTP ${response.status}.`);
        return;
      }
      setCreated({ id: String(body.id), key: body.key, prefix: String(body.prefix) });
      setInvokeKey(body.key);
      setMessage("Key created. Copy it now; it is not stored in plain text.");
      await load();
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }

  async function revoke(id: string) {
    const response = await fetch(`${API_BASE}/api/v1/api-keys/${id}`, {
      method: "DELETE",
      headers: { "X-Admin-Token": adminToken },
    });
    if (!response.ok && response.status !== 404) {
      setMessage(`Revoke failed with HTTP ${response.status}.`);
      return;
    }
    setMessage("Key revoked.");
    await load();
  }

  async function invoke() {
    setRunResult(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/public/runs`, {
        method: "POST",
        headers: { "content-type": "application/json", "X-API-Key": invokeKey },
        body: JSON.stringify({ workflowId, input: { question } }),
      });
      const body = (await response.json().catch(() => null)) as
        | { runId?: string; detail?: { code?: string; message?: string } }
        | null;
      if (!response.ok || !body?.runId) {
        setMessage(
          body?.detail?.code
            ? `${body.detail.code}: ${body.detail.message}`
            : `Invoke failed with HTTP ${response.status}.`,
        );
        return;
      }
      for (let attempt = 0; attempt < 30; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 500));
        const statusResponse = await fetch(`${API_BASE}/api/v1/runs/${body.runId}`);
        if (!statusResponse.ok) continue;
        const status = (await statusResponse.json()) as {
          status: string;
          output: unknown;
          error: { message?: string } | null;
        };
        const text =
          status.output && typeof status.output === "object"
            ? String((status.output as Record<string, unknown>).text ?? JSON.stringify(status.output))
            : String(status.output ?? "");
        setRunResult(`${status.status}: ${status.error?.message ?? text}`);
        if (["succeeded", "failed", "cancelled"].includes(status.status)) return;
      }
    } catch {
      setMessage(`Could not reach the API at ${API_BASE}.`);
    }
  }

  return (
    <main className="container max-w-4xl py-10">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">API keys</h1>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <Link href="/workflows" className="hover:text-foreground">
            Workflows
          </Link>
        </div>
      </header>

      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        Public invocation runs the published version of a workflow with the mock provider. Keys are
        stored as SHA-256 hashes and shown once. Key management requires the operator token set in
        ADMIN_TOKEN, because there is no user authentication yet.
      </p>

      {message ? <p className="mt-3 text-xs text-amber-200">{message}</p> : null}

      <section className={`${card} mt-5`}>
        <h2 className="text-xs font-medium text-muted-foreground">Operator token</h2>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            type="password"
            value={adminToken}
            onChange={(event) => setAdminToken(event.target.value)}
            placeholder="ADMIN_TOKEN"
            className={`${input} min-w-[220px] flex-1`}
          />
          <button type="button" className={button} onClick={() => void load()}>
            Load keys
          </button>
        </div>
      </section>

      <section className={`${card} mt-4`}>
        <h2 className="text-xs font-medium text-muted-foreground">Create a key</h2>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={`${input} min-w-[220px] flex-1`}
          />
          <button
            type="button"
            className={button}
            onClick={() => void create()}
            disabled={!adminToken || !name.trim()}
          >
            Create key
          </button>
        </div>
        {created ? (
          <div className="mt-3 rounded-md border border-emerald-500/40 bg-emerald-500/10 p-3">
            <p className="text-[11px] text-emerald-200">
              Copy this key now. Only the hash is stored.
            </p>
            <code className="mt-1 block break-all font-mono text-[11px] text-emerald-100">
              {created.key}
            </code>
          </div>
        ) : null}

        <ul className="mt-3 space-y-1">
          {keys.map((key) => (
            <li
              key={key.id}
              className="flex flex-wrap items-center gap-2 rounded-md border border-border/60 px-2 py-1 text-[11px]"
            >
              <span className="font-mono">{key.prefix}…</span>
              <span className="text-muted-foreground">{key.name}</span>
              {key.revokedAt ? <span className="text-red-300">revoked</span> : null}
              {key.lastUsedAt ? (
                <span className="text-muted-foreground">
                  used {new Date(key.lastUsedAt).toLocaleTimeString()}
                </span>
              ) : null}
              {!key.revokedAt ? (
                <button
                  type="button"
                  className="ml-auto text-[10px] text-muted-foreground hover:text-foreground"
                  onClick={() => void revoke(key.id)}
                >
                  Revoke
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      </section>

      <section className={`${card} mt-4`}>
        <h2 className="text-xs font-medium text-muted-foreground">Invoke a published workflow</h2>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <input
            value={workflowId}
            onChange={(event) => setWorkflowId(event.target.value)}
            placeholder="workflow id"
            className={input}
          />
          <input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="question"
            className={input}
          />
          <input
            value={invokeKey}
            onChange={(event) => setInvokeKey(event.target.value)}
            placeholder="af_..."
            className={`${input} sm:col-span-2`}
          />
        </div>
        <button
          type="button"
          className={`${button} mt-2`}
          onClick={() => void invoke()}
          disabled={!workflowId || !invokeKey}
        >
          Send public request
        </button>
        {runResult ? (
          <p className="mt-3 text-[11px]" data-testid="public-run">
            {runResult}
          </p>
        ) : null}
      </section>
    </main>
  );
}
