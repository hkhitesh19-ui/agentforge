"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

interface SessionSummary {
  id: string;
  title: string;
  messageCount: number;
  updatedAt: string;
}

export default function SessionsPage() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [title, setTitle] = useState("Support conversation");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/api/v1/sessions`);
      if (!response.ok) throw new Error(String(response.status));
      setSessions((await response.json()) as SessionSummary[]);
    } catch {
      setNotice(`Could not load sessions from ${API_BASE}.`);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function create() {
    setBusy(true);
    setNotice(null);
    try {
      const response = await fetch(`${API_BASE}/api/v1/sessions`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ title }),
      });
      if (!response.ok) {
        setNotice(`Create failed with HTTP ${response.status}.`);
        return;
      }
      await load();
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    try {
      const response = await fetch(`${API_BASE}/api/v1/sessions/${id}`, { method: "DELETE" });
      if (!response.ok && response.status !== 404) {
        setNotice(`Delete failed with HTTP ${response.status}.`);
        return;
      }
      setSessions((current) => current.filter((session) => session.id !== id));
    } catch {
      setNotice(`Could not reach the API at ${API_BASE}.`);
    }
  }

  return (
    <main className="container max-w-3xl py-10">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-5">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          AgentForge
        </Link>
        <span className="text-muted-foreground/50">/</span>
        <h1 className="text-lg font-semibold tracking-tight">Sessions</h1>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          <Link href="/builder" className="hover:text-foreground">
            Builder
          </Link>
          <Link href="/chat" className="hover:text-foreground">
            Chat
          </Link>
        </div>
      </header>

      <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
        A session stores a short-term transcript in Postgres. Successful runs with a session id
        append the question and the answer, and the next run receives the recent turns as context.
        The transcript is capped at 50 messages.
      </p>

      <section className="mt-5 flex flex-wrap items-end gap-2">
        <div className="flex-1">
          <label className="text-[11px] text-muted-foreground" htmlFor="session-title">
            New session title
          </label>
          <input
            id="session-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary"
          />
        </div>
        <button
          type="button"
          onClick={create}
          disabled={busy || title.trim().length === 0}
          className="rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground disabled:opacity-50"
        >
          {busy ? "Creating..." : "Create session"}
        </button>
      </section>

      {notice ? <p className="mt-3 text-xs text-amber-200">{notice}</p> : null}

      <ul className="mt-5 space-y-2">
        {sessions.length === 0 ? (
          <li className="rounded-lg border border-border bg-card/60 p-4 text-xs text-muted-foreground">
            No sessions yet.
          </li>
        ) : null}
        {sessions.map((session) => (
          <li
            key={session.id}
            className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card/60 p-3"
          >
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm">{session.title}</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                {session.messageCount} messages · updated{" "}
                {new Date(session.updatedAt).toLocaleString()}
              </p>
            </div>
            <Link
              href={`/chat?session=${session.id}`}
              className="rounded-md border border-border px-2 py-1 text-[11px] hover:border-primary"
            >
              Resume in chat
            </Link>
            <button
              type="button"
              onClick={() => void remove(session.id)}
              className="rounded-md border border-red-500/40 px-2 py-1 text-[11px] text-red-300 hover:bg-red-500/10"
            >
              Delete
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}
