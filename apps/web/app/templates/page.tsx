"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface Template {
  id: string;
  title: string;
  useCase: string;
  summary: string;
  status: string;
  requirements: string[];
  approvals: string[];
}

const card = "rounded-xl border border-border bg-card/60 p-4";
const button =
  "rounded-md border border-border px-3 py-1.5 text-xs hover:border-primary disabled:opacity-40";

export default function TemplatesPage() {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [imported, setImported] = useState<{ id: string; name: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const response = await fetch(`${API_BASE}/api/v1/templates`);
        if (!response.ok) {
          setNotice(`Could not load templates (HTTP ${response.status}).`);
          return;
        }
        setTemplates((await response.json()) as Template[]);
      } catch {
        setNotice(`Could not reach the API at ${API_BASE}.`);
      }
    })();
  }, []);

  async function importTemplate(template: Template) {
    setNotice(null);
    setBusy(template.id);
    try {
      const response = await fetch(`${API_BASE}/api/v1/templates/${template.id}/import`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!response.ok) {
        setNotice(`Import failed with HTTP ${response.status}.`);
        return;
      }
      const body = (await response.json()) as { id: string; name: string };
      setImported(body);
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.3em] text-muted-foreground">AgentForge/</p>
          <h1 className="mt-1 text-2xl font-semibold">Templates</h1>
        </div>
        <nav className="flex gap-3 text-xs text-muted-foreground">
          <Link className="hover:text-foreground" href="/">
            Home
          </Link>
          <Link className="hover:text-foreground" href="/builder">
            Builder
          </Link>
          <Link className="hover:text-foreground" href="/workflows">
            Workflows
          </Link>
        </nav>
      </header>

      <p className="mt-3 max-w-3xl text-sm text-muted-foreground">
        Importing creates a draft you can edit, publish and run. Templates marked{" "}
        <span className="text-amber-300">needs configuration</span>{" "}
        use a tool that requires
        credentials or ingested data; they are not live integrations until those are configured.
      </p>

      {notice ? (
        <p role="alert" className="mt-4 rounded-md bg-amber-500/10 p-2 text-xs text-amber-200">
          {notice}
        </p>
      ) : null}

      {imported ? (
        <p className="mt-4 rounded-md bg-emerald-500/10 p-2 text-xs text-emerald-200">
          Draft created: {imported.name} ({imported.id.slice(0, 8)}).{" "}
          <Link className="underline" href="/workflows">
            Open workflows to publish and run it
          </Link>
          .
        </p>
      ) : null}

      <ul className="mt-6 grid gap-4 md:grid-cols-2">
        {templates.map((template) => (
          <li key={template.id} className={card} data-testid={`template-${template.id}`}>
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">
                  Use case {template.useCase}
                </p>
                <h2 className="mt-1 text-sm font-medium">{template.title}</h2>
              </div>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] ${
                  template.status === "runnable"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                {template.status}
              </span>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{template.summary}</p>
            <ul className="mt-2 space-y-1 text-[11px] text-muted-foreground">
              {template.requirements.map((item) => (
                <li key={item}>· {item}</li>
              ))}
            </ul>
            {template.approvals.length > 0 ? (
              <p className="mt-2 text-[11px] text-amber-300">
                Requires approval: {template.approvals.join(", ")}
              </p>
            ) : null}
            <button
              type="button"
              onClick={() => void importTemplate(template)}
              disabled={busy !== null}
              className={`mt-3 ${button}`}
            >
              {busy === template.id ? "Creating draft..." : "Create draft"}
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}
