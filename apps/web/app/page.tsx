import { ArrowRight, Boxes, FileJson2, GitBranch, Server, ShieldCheck, Workflow } from "lucide-react";
import Link from "next/link";

import { SchemaDemo } from "@/components/schema-demo";

const verified = [
  {
    icon: FileJson2,
    title: "One workflow contract",
    body: "Zod on the web, Pydantic on the API, pinned by 16 shared JSON fixtures and a single manifest.",
    stat: "16 fixtures",
  },
  {
    icon: Workflow,
    title: "Graph rules, not just shapes",
    body: "Single start, reachable nodes, and cycles rejected unless the back edge is an explicit loop with an iteration limit.",
    stat: "13 issue codes",
  },
  {
    icon: GitBranch,
    title: "Compiler with real guards",
    body: "Validated graphs compile to a LangGraph StateGraph. Max steps, wall-clock timeout, loop iterations and tool rounds are all bounded.",
    stat: "MockLLM by default",
  },
  {
    icon: Boxes,
    title: "An agent that talks to another service",
    body: "The shop template calls a bundled order API over HTTP with a bearer token, branches on the result, and creates a real support ticket when the order is unknown.",
    stat: "orders.lookup + handoff",
  },
  {
    icon: Server,
    title: "Validation and test runs over HTTP",
    body: "Validate and execute endpoints return typed issues, node steps and tool activity. Runs are queued, persisted and streamed - no prompts or tool arguments leak to the browser.",
    stat: "FastAPI + Postgres",
  },
];

const roadmap = [
  ["P0", "Monorepo, shared schema, compose stack, CI"],
  ["P1", "LangGraph compiler, validation, MockLLM"],
  ["P2", "Redis queue, worker, SSE streaming, chat UI"],
  ["P3", "React Flow canvas, palette, config, save/load"],
  ["P4", "Tool registry with SSRF and read-only SQL guards"],
  ["P5", "Sessions, checkpoints, document retrieval"],
  ["P6", "Immutable versions, publishing, rollback"],
  ["P7", "Run history, traces, API keys"],
  ["P8", "Sandboxed code execution, Slack/GitHub, approvals"],
  ["P9", "Evaluation datasets, checks, run comparison"],
  ["P10", "Five use-case templates and Playwright E2E"],
  ["P11", "Shop order assistant calling a real order API, with human handoff"],
];

const limitations = [
  "No user authentication or workspaces; the API is local and unauthenticated except for API keys.",
  "OpenAI and Anthropic adapters are unit tested, but no live provider call has been verified here.",
  "Slack and GitHub tools need credentials; without them a run fails with *_NOT_CONFIGURED.",
  "The clinic template never books; it lists demo slots and asks for confirmation.",
  "The shop assistant uses a bundled demo order service with seeded orders, not a real shop.",
  "Evaluations run inline in the API with a 25-case limit and no LLM judge without a provider.",
  "No WebSocket status updates; streaming is SSE only.",
];

export default function HomePage() {
  return (
    <main className="container max-w-6xl py-12">
      <header className="flex flex-col gap-6 border-b border-border pb-10">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
            AF
          </span>
          <span className="text-lg font-semibold tracking-tight">AgentForge</span>
          <div className="ml-auto flex items-center gap-2 text-xs">
            <Link
              href="/builder"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Open builder
            </Link>
            <Link
              href="/workflows"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Workflows
            </Link>
            <Link
              href="/api-keys"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              API keys
            </Link>
            <Link
              href="/runs"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Run history
            </Link>
            <Link
              href="/templates"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Templates
            </Link>
            <Link
              href="/evaluations"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Evaluations
            </Link>
            <Link
              href="/sessions"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Sessions
            </Link>
            <Link
              href="/tools"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Tools
            </Link>
            <Link
              href="/chat"
              className="rounded-full border border-border px-3 py-1 text-muted-foreground hover:text-foreground"
            >
              Open chat
            </Link>
          </div>
        </div>

        <div className="max-w-3xl space-y-4">
          <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
            Build agents on a canvas. Prove they work.
          </h1>
          <p className="text-base leading-relaxed text-muted-foreground">
            A visual platform for creating, testing, versioning, deploying and monitoring AI
            agents. Built in verifiable phases; this page describes what actually runs today.
          </p>
        </div>
      </header>

      <section className="grid gap-4 py-10 sm:grid-cols-2" aria-label="What is verified">
        {verified.map((item) => (
          <article key={item.title} className="rounded-xl border border-border bg-card/60 p-5">
            <div className="flex items-center justify-between">
              <item.icon className="h-5 w-5 text-primary" aria-hidden />
              <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs text-muted-foreground">
                {item.stat}
              </span>
            </div>
            <h2 className="mt-4 text-base font-medium">{item.title}</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{item.body}</p>
          </article>
        ))}
      </section>

      <section className="rounded-xl border border-border bg-card/60 p-6" aria-label="Schema demo">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-primary" aria-hidden />
          <h2 className="text-base font-medium">Try the contract validator</h2>
        </div>
        <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted-foreground">
          This is the same validator the API calls before it compiles anything. The broken
          variant adds an unflagged cycle, which is rejected with a hint instead of hanging a run.
        </p>
        <div className="mt-4">
          <SchemaDemo />
        </div>
      </section>

      <section className="mt-6 rounded-xl border border-border bg-card/60 p-6">
        <div className="flex items-center gap-2">
          <Boxes className="h-5 w-5 text-primary" aria-hidden />
          <h2 className="text-base font-medium">Run a workflow through the API</h2>
        </div>
        <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted-foreground">
          Runs are queued through Redis, executed by the worker, streamed over SSE and stored
          with node steps, tool calls and timings. Publishing pins an immutable version, and the
          deterministic mock model keeps the demo free of provider keys.
        </p>
      </section>

      <div className="grid gap-6 py-10 lg:grid-cols-2">
        <section className="rounded-xl border border-border bg-card/60 p-6">
          <h2 className="text-base font-medium">Next phases</h2>
          <ul className="mt-4 space-y-3">
            {roadmap.map(([phase, text]) => (
              <li key={phase} className="flex gap-3 text-sm">
                <span className="w-12 shrink-0 font-mono text-xs text-primary">{phase}</span>
                <span className="text-muted-foreground">{text}</span>
                <ArrowRight className="ml-auto h-4 w-4 shrink-0 text-muted-foreground/50" aria-hidden />
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-xl border border-border bg-card/60 p-6">
          <h2 className="text-base font-medium">Known gaps (honest list)</h2>
          <ul className="mt-4 space-y-2 text-sm text-muted-foreground">
            {limitations.map((item) => (
              <li key={item} className="flex gap-2">
                <span aria-hidden className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                {item}
              </li>
            ))}
          </ul>
        </section>
      </div>

      <footer className="border-t border-border pt-6 text-xs text-muted-foreground">
        AgentForge - phases P0-P10. Checks, commands and results are recorded in docs/STATUS.md.
      </footer>
    </main>
  );
}
