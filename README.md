# AgentForge

[![CI](https://github.com/hkhitesh19-ui/agentforge/actions/workflows/ci.yml/badge.svg)](https://github.com/hkhitesh19-ui/agentforge/actions/workflows/ci.yml)

A visual platform for creating, testing, versioning, deploying and monitoring AI agents.

- Live demo: https://agentforge-web-blond.vercel.app (and https://customerpilot.in/agent-builder)
- API health: https://api-production-f3279076.up.railway.app/healthz
- Open source: https://github.com/xyflow/xyflow/pull/6224 (open)
- Code: https://github.com/hkhitesh19-ui/agentforge

**Current state: phases P0-P10 complete.** This repository is built in verifiable
phases. Only what is listed under "What works today" has been implemented and checked.

## What works today

### P0 - foundation
- **One workflow contract, two implementations.** Zod schemas in
  `packages/shared-schema/src` and Pydantic models in `packages/shared-schema/python`, pinned
  by 16 shared JSON fixtures and one manifest. The browser demo validates a graph with the
  same rules the API uses.
- **Graph validation, not just JSON shapes.** Exactly one start node, at least one end node,
  unique ids, no dangling edges, reachability from start, and cycles rejected unless the back
  edge is flagged `isLoop` and `settings.maxIterations` is set. 13 typed issue codes, mirrored
  in TypeScript and Python.
- **Database layer.** SQLAlchemy 2 async models, Alembic migration `0001_create_workflows`
  creating a `workflows` table with a JSONB graph column and a check constraint that the graph
  is a JSON object.
- **Compose topology.** web, api, worker, Postgres 16 + pgvector, Redis 7, plus a sandbox
  profile that is defined but never started (code execution lands in P8).
- **CI** for lint, format check, type check, unit tests, migration against a real Postgres,
  and the Next.js production build.

### P1 - compiler and API
- **LangGraph compiler.** A validated workflow compiles into a `StateGraph`: `start`, `llm`,
  `tool`, `condition` and `end` nodes, static edges, and conditional edges for `true`/`false`
  branches. `memory` and `human_approval` nodes are rejected with a code that
  names the phase that will add them.
- **Bounded execution.** `settings.maxSteps`, `settings.timeoutMs` and
  `settings.maxIterations` are enforced by a guard before every node plus an outer asyncio
  timeout. A single LLM node may use tools for at most 4 rounds. Failures come back as stable
  codes (`STEP_LIMIT_EXCEEDED`, `LOOP_LIMIT_EXCEEDED`, `TIMEOUT`, `TOOL_ERROR`, ...).
- **Provider-agnostic LLM layer.** A `MockLlm` for deterministic tests and demos, plus OpenAI
  and Anthropic adapters that translate tool-calling messages both ways. Translation is unit
  tested; no live provider call has been verified in this environment.
- **Tool seam.** A registry with Pydantic argument validation and one deterministic demo tool
  (`demo.order_status`, in-memory fixture data). Real tools and SSRF/SQL protections are P4/P8.
- **Safe condition expressions.** Conditions are parsed with `ast` and evaluated against a
  whitelist (literals, `input.x`/`output.y` paths, comparisons, `and`/`or`/`not`, `in`).
  Function calls, subscripts, comprehensions, lambdas and private attributes are rejected at
  compile time - no `eval`.
- **HTTP endpoints.** `POST /api/v1/workflows/validate` and `POST /api/v1/workflows/execute`.
  Execute runs synchronously and returns node steps, tool activity, usage (or `null` when the
  provider did not report it) and a typed error. It does not persist runs and does not queue.

### P2 - queue, streaming and chat
- **Shared engine package.** `packages/engine` now holds the compiler, LLM adapters, tool
  registry, run queue and job executor, so the API and the worker run the same code. The worker
  no longer imports the API application.
- **Redis-backed queue.** Jobs move from a queue list to a processing list and are acknowledged
  only when a run ends. On startup the worker requeues anything left in processing, giving
  at-least-once delivery for a single worker.
- **Typed run events.** `node_start`, `node_end`, `token`, `tool_call`, `tool_result`, `error`
  and `done`, each with `runId`, a monotonic `seq` and a timestamp. Events are camelCase and
  never contain prompts, tool arguments or tool results.
- **SSE with replay.** `GET /api/v1/runs/{id}/events` streams from a Redis Stream per run, so a
  late subscriber sees the whole timeline and a reconnect can resume from `Last-Event-ID`.
- **Cancellation.** `POST /api/v1/runs/{id}/cancel` sets a flag the worker checks between nodes
  and before each model call; a cancelled run ends with status `cancelled`.
- **Chat UI.** `/chat` posts a run, opens an `EventSource`, renders the streamed answer, node
  timeline and tool activity, and can cancel. The event reducer is unit tested.
- **Honest token streaming.** The mock emits word-sized `token` deltas. The OpenAI and Anthropic
  adapters do not stream yet, so for them one `token` event carries the whole message; this is
  documented rather than presented as token-level streaming.
- **Secret redaction.** Error messages pass through `redact_text`, which masks API keys, bearer
  tokens, `password=`-style values and credentials embedded in URLs.

### P3 - visual builder
- `/builder` uses React Flow with the eight contract node types. The palette adds nodes, the
  canvas moves and connects them, and the right panel edits node config or workflow settings.
- Edge rules are enforced at connect time: no self loops, no edges from End, no edges into Start,
  no duplicate edges, condition nodes require a `true`/`false` handle, and one edge per branch.
  A cycle is rejected unless loop edges are enabled and `maxIterations` is set; accepted loops are
  stored with `isLoop: true`.
- Zustand store with a 50-step undo/redo history and explicit Save/Load to `localStorage`.
  Autosave is intentionally not implemented yet.
- JSON import/export validates the document shape (Zod) and surfaces structural issues as
  warnings, so drafts load; the Validate button and every run enforce the full graph rules.
- The same panel can run the graph in the worker and show the streamed answer and timeline.
- Config forms cover every node type. `memory` and `human_approval` are marked
  "planned" because the compiler rejects them.

### P4 - tool registry and safe tools
- Tools declare a name, description, Pydantic argument model, JSON schema and a safety note.
  `GET /api/v1/tools` returns the catalogue; `POST /api/v1/tools/{name}/test` runs one tool
  through the same validation the worker uses.
- `http.request`: http/https only, no credentials in the URL, private/loopback/link-local/
  reserved addresses rejected (IPv4, IPv6, IPv4-mapped), metadata hostnames blocked, auth headers
  forbidden, redirects not followed, 64 KB response cap, 10 s timeout. Optional
  `HTTP_TOOL_ALLOWED_HOSTS` allowlist.
- `sql.query_readonly`: one SELECT/WITH statement, comments and write keywords rejected,
  SQLite opened read-only with `query_only`, row and 3 s time limits, local demo dataset only.
- `web.search`: deterministic mock adapter that reports `live: false`; no live provider exists.
- `demo.order_status`: in-memory fixture tool.
- `/tools` lists the catalogue with schemas, safety notes and a test form.
- Known residual risk: DNS rebinding between the pre-flight check and httpx's own resolution.
  The allowlist removes it; without an allowlist it remains documented, not hidden.

### P5 - sessions and document retrieval
- `sessions` table stores a short-term transcript in JSONB. Successful runs started with a
  `sessionId` append the question and answer in the worker; the transcript is capped at 50
  messages and the next run receives the recent turns as context.
- `/sessions` creates, lists, resumes and deletes sessions. `/chat?session=<id>` loads the
  transcript and passes the session id on each run.
- `documents` and `document_chunks` use pgvector (256 dimensions, HNSW cosine index). Ingestion
  chunks at 400 characters with 80 overlap and embeds each chunk.
- `POST /api/v1/documents`, `GET /api/v1/documents`, `DELETE /api/v1/documents/{id}` and
  `POST /api/v1/documents/search` are implemented.
- `docs.search` is registered for workflows and returns passages with title, chunk index and
  cosine similarity.
- The embedding is a deterministic lexical hashing model, not a semantic model. It makes offline
  retrieval testable; a provider embedding can replace it without changing storage or search.

### P6 - versions, publishing and API keys
- `POST/GET/PUT/DELETE /api/v1/workflows` store drafts; publishing snapshots the draft into an
  immutable `workflow_versions` row. Publishing an unchanged draft reuses the latest version.
- `GET /api/v1/workflows/{id}/versions`, `POST .../publish`, `POST .../rollback` and
  `GET .../versions/{a}/compare/{b}` are implemented. Rollback only moves the published pointer.
- Runs accept `workflowId` (published version) or `versionId` (pinned). The queued payload and the
  run status record both ids, so a run is traceable to the exact graph it executed.
- `/workflows` lists saved workflows, publishes, shows versions, compares two versions, rolls back
  and runs the published version. The builder saves drafts to the server and publishes.
- API keys are stored as SHA-256 hashes with a short prefix. Creation, listing and revocation
  require `X-Admin-Token` matching `ADMIN_TOKEN`; without it the endpoints return 503.
- `POST /api/v1/public/runs` with `X-API-Key` runs the published version only, with the mock
  provider, and is limited to 30 requests per minute per key. `/api-keys` drives the flow.

### P7 - durable run history and trace timeline
- The worker writes each finished run to Postgres: `runs`, `run_steps`, `run_tool_calls` and
  `run_events`. Parsing is done from the same events the UI streamed (`agentforge_engine.history`).
- `GET /api/v1/runs` lists persisted runs (optional `workflowId`, max 100). `GET
  /api/v1/runs/{id}/trace` returns the run, input, output or error, node steps, tool calls and
  every persisted event.
- `GET /api/v1/runs/{id}` falls back to Postgres when the Redis hash expired, and the SSE endpoint
  replays persisted events when the Redis stream is gone.
- `/runs` shows the run list, a node timeline with per-node durations, tool calls and expandable
  events for replay.
- Duration is measured from event timestamps. Tokens and cost are only shown when the provider
  reported them; the mock provider reports no usage, so the UI says "usage unavailable" and
  "cost unavailable" instead of inventing numbers. No pricing table is implemented.
- Re-running a job after a crash is idempotent: history rows are replaced by `run_id`.


### P8 - sandboxed code and approval-gated integrations
- `apps/sandbox` is a separate FastAPI service. `POST /execute` refuses to run unless
  `SANDBOX_ENABLED=true` and the request carries the shared `SANDBOX_TOKEN` (constant-time
  compare). It runs as an unprivileged user in a container with `read_only`, a 64 MB tmpfs,
  dropped capabilities, `no-new-privileges`, 256 MB memory and 64 PIDs.
- Each snippet runs in its own subprocess with `-I`, a scrubbed environment, a fresh process
  group, `RLIMIT_AS` (256 MB), `RLIMIT_CPU`, `RLIMIT_FSIZE` (1 MB), `RLIMIT_NOFILE` and a
  wall-clock timeout that kills the whole group. Output is capped at 16 KB. The API process
  never runs submitted code; it forwards to the sandbox like the worker does.
- `code.execute` reports `timedOut`, `exitCode` and `durationMs` honestly. A timed-out snippet
  returns `exitCode: -9` and `timedOut: true`; it is not reported as a success.
- `slack.post_message` posts to `SLACK_WEBHOOK_URL`; `github.create_comment` posts to
  `GITHUB_API_BASE` with `GITHUB_TOKEN`. The webhook and token stay server-side, and the GitHub
  API base is configuration, not tool input, so a run cannot redirect the token.
- **Approval gate.** These three tools are marked `consequential`. The registry rejects them
  unless the run payload lists them in `approvals`. `POST /api/v1/runs` accepts up to 20
  approvals; the builder's test panel has an "Approved tools" field, and the tools page has an
  "I approve this external action" checkbox before testing. Public API-key runs cannot approve
  anything, so a published workflow that needs a consequential tool fails with
  `APPROVAL_REQUIRED` instead of acting silently.
- The tool catalogue exposes `consequential` so the UI can label risk instead of hiding it.


### P9 - evaluations
- Datasets belong to a workflow and hold up to 25 cases, each with `name`, `input` and an
  `expected` object. `POST/GET /api/v1/workflows/{id}/datasets` and `GET /api/v1/datasets/{id}`.
- `POST /api/v1/datasets/{id}/runs` executes every case against the published version (or an
  explicit `versionId`), with the mock provider by default, and stores one row per case with its
  checks. `GET /api/v1/datasets/{id}/runs`, `GET /api/v1/evaluation-runs/{id}`.
- Deterministic checks: run status, `contains`/`notContains` text, required tools, max duration
  and max steps. Each check returns a `detail` string such as `missing: refunded`, so a score is
  explainable.
- `GET /api/v1/evaluations/compare?left=&right=` compares two runs of the same dataset and
  reports the score delta plus a per-case status/score diff.
- The optional LLM judge is a callable in the engine. The API supplies one only when a real
  provider is configured; with the mock provider the check is stored as `skipped` and the
  summary says `judge: unavailable`, never "passed".
- `/evaluations` creates datasets from JSON, runs them, shows every check, and compares runs.


### P10 - use-case templates and release
- Five templates live in the engine package and are served by `GET /api/v1/templates`.
  `POST /api/v1/templates/{id}/import` creates a draft workflow; publishing and running stay
  explicit. Import never publishes.
- Each template states whether it is `runnable` or `needs-configuration`, what it requires, and
  which tools need approval. A calls the bundled order service (see P11); B and D run with
  fixture data; C needs ingested documents; E needs `GITHUB_TOKEN` and an approval for
  `github.create_comment`.
- `/templates` lists the catalogue and imports a draft in one click.
- `apps/web/e2e/templates.spec.ts` drives the real flow: open `/templates`, import the shop
  template, land on `/workflows`, and confirm the draft is listed. It cleans up the draft through
  the API afterwards.

### P11 - the shop order assistant runs against a real service
- `apps/order-service` is a small FastAPI service with SQLite storage, bearer auth and two
  resources: `GET /orders/{id}` and `POST /handoffs`. It fails closed when `ORDER_API_TOKEN` is
  empty (503) instead of running unauthenticated.
- Two new engine tools: `orders.lookup` (calls the service, maps a 404 to `found: false`) and
  `support.create_handoff` (writes a ticket). Neither is approval-gated: neither is destructive
  outside the demo service.
- The shop template now branches on `output.result.found`: a known order is summarized by the
  LLM; an unknown order creates a ticket and the reply mentions the ticket id.
- The tool node now hands its result to the next LLM node as a system message
  (`Tool result from the previous step: ...`), so answers are grounded in tool output rather
  than the prompt alone.
- `/chat?workflow=<id>` runs a published workflow, and `/workflows` has an "Open chat" link for
  published drafts. That is the end-user path: import, publish, chat.
- Verified live: chat run `cdb57b7db4884b15b2ca4f78b3fd3b7c` showed
  `orders.lookup` -> `condition routed to false` -> `support.create_handoff` -> `llm`, and the
  order service listed ticket `HND-92C400` for "Where is order 9999?".

Not implemented yet: user authentication and workspaces, live
Slack/GitHub credentials in this environment.



## Architecture

```mermaid
flowchart LR
  subgraph Client
    WEB["Next.js 15 web<br/>apps/web<br/>status + /chat"]
  end

  subgraph Backend
    API["FastAPI - apps/api<br/>workflows, runs, SSE"]
    WORKER["Worker - apps/worker<br/>queue consumer"]
    ENGINE["agentforge-engine<br/>compiler, LLM adapters, tools, jobs"]
  end

  SHARED["packages/shared-schema<br/>Zod + Pydantic + fixtures"]
  PG[("PostgreSQL 16<br/>pgvector")]
  REDIS[("Redis 7<br/>queue, processing list, event streams")]
  SANDBOX["Sandbox - apps/sandbox<br/>separate container, token-gated"]
  ORDERS["Order service - apps/order-service<br/>bundled demo API, bearer auth, SQLite"]

  WEB -->|"POST run, GET events (SSE)"| API
  API --> ENGINE
  WORKER --> ENGINE
  API --> REDIS
  WORKER --> REDIS
  API --> PG
  SHARED -.-> WEB
  SHARED -.-> ENGINE
  WORKER -->|"code.execute (token)"| SANDBOX
  API -->|"tool test (token)"| SANDBOX
  WORKER -->|"orders.lookup / support.create_handoff"| ORDERS
  API -->|"orders.lookup / support.create_handoff"| ORDERS
```

Every arrow above exists today.

## Monorepo layout

```
apps/web                  Next.js App Router, Tailwind, shadcn/ui base
apps/api                  FastAPI, compiler, LLM adapters, tools, SQLAlchemy, Alembic
apps/worker               Redis queue consumer (run execution)
apps/sandbox              Token-gated Python execution service (separate container)
apps/order-service        Bundled order API for the shop template (bearer auth, SQLite)
packages/shared-schema    Zod + Pydantic contract, shared fixtures, both test suites
packages/engine           Python execution engine: compiler, LLM, tools, queue, jobs
docs                      STATUS, INTERVIEW_NOTES, ARCHITECTURE
docker-compose.yml        web, api, worker, sandbox, order-service, postgres, redis
.github/workflows/ci.yml  lint, typecheck, tests, build, compose validation
```

## Quickstart (Docker Compose)

Requirements: Docker with Compose v2. Ports 3000, 8000, 8100, 8200, 5432 and 6379 must be free.

```bash
cp .env.example .env
docker compose up --build
open http://localhost:3000
```

What you should see:

- `http://localhost:3000` links to the builder, workflows, runs, chat, sessions and tools pages.
- `http://localhost:8000/healthz` returns `{"status":"ok",...}`.
- `http://localhost:8000/readyz` returns `{"status":"ready","checks":{"database":"ok","redis":"ok"}}`.
- `http://localhost:8100/healthz` returns `{"status":"ok"}` from the sandbox container.
- `docker compose logs worker` shows the Redis connection and `run ... finished` lines.
- `http://localhost:3000/builder` opens the canvas; `http://localhost:3000/chat` is a minimal chat client.

Run a workflow through the API (deterministic mock model, no keys needed):

```bash
curl -sS localhost:8000/api/v1/workflows/execute \
  -H 'content-type: application/json' \
  -d '{
    "graph": {
      "schemaVersion": "1",
      "name": "Smoke test",
      "nodes": [
        {"id": "start", "type": "start"},
        {"id": "answer", "type": "llm"},
        {"id": "end", "type": "end"}
      ],
      "edges": [
        {"id": "e1", "source": "start", "target": "answer"},
        {"id": "e2", "source": "answer", "target": "end"}
      ]
    },
    "input": {"question": "Where is order 1001?"}
  }'
```

You should get `"status": "succeeded"`, three node steps and `"usage": null` (the mock does not
invent token counts).

Watch a run stream over SSE:

```bash
RUN_ID=$(curl -sS localhost:8000/api/v1/runs \
  -H 'content-type: application/json' \
  -d "{\"graph\": $(cat packages/shared-schema/fixtures/valid/basic-linear.json), \"input\": {}}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["runId"])')
curl -N localhost:8000/api/v1/runs/$RUN_ID/events
```

The stream ends with a `done` event. Reconnecting with `Last-Event-ID` replays only newer events.

The API container runs `alembic upgrade head` before starting. That is convenient locally; a
production deploy should run migrations as a separate release step.

## Local development (without Docker)

Python 3.11 and Node 20.11+ are required. `uv` is used for Python environments.

```bash
# 1. Postgres + Redis only
docker compose up -d postgres redis

# 2. Python projects (each has its own uv environment and lockfile)
cd packages/shared-schema/python && uv sync --python 3.11
cd ../../../apps/api && uv sync --python 3.11 && uv run alembic upgrade head
cd ../worker && uv sync --python 3.11

# 3. Node workspace
cd ../.. && npm install && npm run dev:web

# 4. API and worker (separate terminals)
cd apps/api && uv run uvicorn app.main:app --reload --port 8000
cd apps/worker && uv run python -m worker.main
```

## Environment variables

Everything is read from the environment (or a local `.env`). No credentials are hard-coded.
Values below are local development defaults from `.env.example`, not secrets.

| Variable | Used by | Default | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | api, alembic | `postgresql+asyncpg://agentforge:agentforge_local_dev@localhost:5432/agentforge` | Async SQLAlchemy URL. Compose overrides the host to `postgres`. |
| `REDIS_URL` | api, worker | `redis://localhost:6379/0` | Queue/event backend. Compose overrides the host to `redis`. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | postgres, api | `agentforge` / `agentforge_local_dev` / `agentforge` | Local database bootstrap. |
| `POSTGRES_PORT` / `REDIS_PORT` / `API_PORT` | compose | `5432` / `6379` / `8000` | Host port mapping. |
| `APP_ENV` | api | `development` | `test` switches the DB engine to NullPool (see design notes). |
| `LOG_LEVEL` | api, worker | `INFO` | Log verbosity. |
| `API_CORS_ORIGINS` | api | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated allowed origins. |
| `NEXT_PUBLIC_API_BASE_URL` | web | `http://localhost:8000` | Browser-facing API base URL. |
| `OPENAI_API_KEY` | api (execute) | empty | Read only when `provider: "openai"` is requested. Never logged or returned. |
| `ANTHROPIC_API_KEY` | api (execute) | empty | Read only when `provider: "anthropic"` is requested. Never logged or returned. |
| `ADMIN_TOKEN` | api | empty | Operator token for API key management. Empty disables those endpoints (503). |
| `HTTP_TOOL_ALLOWED_HOSTS` | worker, api | empty | Optional comma-separated allowlist for `http.request`. |
| `SQL_DEMO_DB_PATH` | worker, api | bundled temp path | Location of the read-only demo SQLite dataset. |
| `SANDBOX_URL` / `SANDBOX_TOKEN` | worker, api | `http://sandbox:8100` / `dev-sandbox-token` | Sandbox endpoint and shared token. Change the token outside local dev. |
| `SANDBOX_ENABLED` | sandbox | `true` (compose) | `false` makes `/execute` return 503. |
| `SANDBOX_PORT` | compose | `8100` | Host port for the sandbox. |
| `SLACK_WEBHOOK_URL` | worker, api | empty | Webhook for `slack.post_message`. Empty means `SLACK_NOT_CONFIGURED`. |
| `GITHUB_TOKEN` / `GITHUB_API_BASE` | worker, api | empty / `https://api.github.com` | Token for `github.create_comment`; base URL is fixed by config. |
| `ORDER_API_URL` / `ORDER_API_TOKEN` | worker, api | `http://order-service:8200` / `dev-order-token` | Endpoint and bearer token for `orders.lookup` and `support.create_handoff`. Empty token on the service side means it refuses every request. |
| `ORDER_SERVICE_PORT` | compose | `8200` | Host port for the bundled order service. |
| `ORDER_DB_PATH` | order-service | `/app/data/orders.db` | SQLite file; the compose volume keeps tickets across restarts. |

## The workflow contract (v1)

A workflow is one JSON document:

```json
{
  "schemaVersion": "1",
  "name": "Basic linear assistant",
  "nodes": [
    { "id": "start", "type": "start", "config": {} },
    { "id": "answer", "type": "llm", "config": { "model": "mock-llm" } },
    { "id": "end", "type": "end", "config": {} }
  ],
  "edges": [
    { "id": "e1", "source": "start", "target": "answer" },
    { "id": "e2", "source": "answer", "target": "end" }
  ],
  "settings": { "maxSteps": 20, "timeoutMs": 60000 }
}
```

Node types: `start`, `llm`, `tool`, `condition`, `memory`, `human_approval`, `sub_agent`,
`end`. Unknown fields and unknown node config keys are rejected rather than silently dropped.
Validation rules and issue codes are documented in `docs/ARCHITECTURE.md`.

## Design decisions and trade-offs

**Two implementations plus shared fixtures, instead of code generation.**
Zod and Pydantic are each written by hand in the shape the rest of the stack expects, and the
same fixture manifest drives both test suites. Trade-off: the schema is expressed twice. In
exchange there is no codegen step, no generated-code review burden, and each side stays
idiomatic. Drift fails a test instead of reaching users.

**Validation returns typed issues instead of raising.**
`validateWorkflowGraph` / `validate_workflow_graph` return `ok` plus a list of issues with
codes such as `UNEXPECTED_CYCLE`. The canvas can render every problem at once, and the API can
return the same payload later. Trade-off: callers must check `ok` instead of relying on
exceptions.

**Cycles are opt-in, not banned.**
Any back edge must set `isLoop: true` and the workflow must set `settings.maxIterations`.
Unflagged cycles fail with a message that explains the fix. This keeps accidental infinite
loops out of the compiler in P1 while allowing deliberate retry loops.

**`schemaVersion` is stored per row.**
The `workflows` table keeps the version the graph was saved with. When the contract changes,
stored graphs can be migrated deliberately instead of being re-interpreted under new rules.

**NullPool for tests.**
pytest-asyncio gives each test its own event loop, and pooled asyncpg connections cannot be
reused across loops. `APP_ENV=test` switches the engine to NullPool so the suite is
deterministic. The initial version was flaky; this is the fix and it is covered by the
database tests running three times in a row locally.

**The worker is honest about being a skeleton.**
It is a real process with a real Redis connection, but it registers no handlers. Shipping an
idle process that logs that fact is better than pretending queueing works.

**The sandbox is a defined-but-disabled profile.**
`docker compose --profile sandbox up` starts a container with no network, a read-only
filesystem, dropped capabilities and memory/PID limits. Nothing invokes it until P8. Defining
the constraint early documents the intended isolation boundary.

**Compile errors instead of silent degradation.**
Unsupported node types, unregistered tools, condition nodes without both branches and dead-end
nodes fail compilation with a stable code. Dropping a node would produce a workflow that looks
like it ran but did not do what the author drew.

**Two ways to call a tool, deliberately.**
An `llm` node may list tools and runs a bounded ReAct loop inside that node (call model, execute
requested tools, feed results back). A `tool` node executes one tool deterministically at a
fixed point in the graph. The first is for agentic behaviour, the second for explicit steps.
Trade-off: two concepts to learn, but no hidden magic about when tools run.

**`ast`-based condition expressions, never `eval`.**
Workflow documents are user input. The evaluator accepts a small grammar and rejects function
calls, subscripts, comprehensions, lambdas and private attributes at compile time. Trade-off:
no arbitrary Python in conditions. That is the point.

**Honest usage reporting.**
`TokenUsage` is `null` unless every LLM call in the run reported it. The mock never reports
usage. No token counts or costs are estimated in P1.

**Run records carry status, not reasoning.**
Node steps contain a short summary (`answered after 1 tool round(s)`), timing and an error
code. Prompts, tool arguments and tool results are not returned to the client, so hidden
reasoning and secrets do not leak through the API. A test asserts this.

**The contract bug that P1 caught.**
The `llm.tools` field used the node-id pattern, which forbids dots, so `demo.order_status` was
rejected. The fixture-driven parity suite made the failure obvious, and the fix added a
separate tool-name pattern on both sides plus a fixture that pins it.

## Tests and checks

Commands and their last local results are recorded in `docs/STATUS.md`. Summary:

| Area | Command | Last result |
| --- | --- | --- |
| Shared contract (Python) | `cd packages/shared-schema/python && uv run pytest` | 24 passed |
| Shared contract (TypeScript) | `npm test --workspace @agentforge/shared-schema` | 23 passed |
| Engine (compiler, LLM, tools, queue, jobs, history, checks, order tools) | `cd packages/engine && uv run pytest` | 155 passed |
| API (workflows, versions, runs, SSE, evaluations, templates, DB) | `cd apps/api && uv run pytest` | 82 passed |
| Order service (auth, lookup, handoff, fail-closed) | `cd apps/order-service && uv run pytest` | 7 passed |
| Worker | `cd apps/worker && uv run pytest` | 11 passed |
| Sandbox (executor limits + HTTP auth) | `cd apps/sandbox && uv run pytest` | 11 passed |
| Web | `npm test --workspace @agentforge/web` | 47 passed |
| Lint / types | `npm run lint && npm run typecheck`, `uv run ruff check .`, `uv run mypy` | clean |
| Build | `npm run build --workspace @agentforge/web` | succeeded |
| Compose | `docker compose config --quiet` | valid |
| E2E (template import, shop chat with handoff) | `npx playwright install chromium && npm run test:e2e` (compose stack running) | 2 passed |

360 tests across eight suites plus two Playwright E2E tests. Line coverage percentages are **not** measured yet; do not
quote a coverage number until a coverage run is added.

## Demo walkthrough (P8)

1. `docker compose up --build`, then open `http://localhost:3000`.
2. `/builder`: load the sample, validate, run it, and watch node and tool events arrive over SSE.
3. `/tools`: test `demo.order_status` and `sql.query_readonly` without approval. Tick
   "I approve this external action" on `code.execute` and run `print(6 * 7)` - the result comes
   back from the sandbox container with `stdout: "42\n"`.
4. Run a workflow whose tool node uses `code.execute` with `approvals: ["code.execute"]`:
   `status: succeeded`, output `stdout: "42\n"`. Repeat without approvals: the run fails with
   `APPROVAL_REQUIRED`. Use `while True: pass` with `timeout_seconds: 0.5` to see
   `timedOut: true`, `exitCode: -9`.
5. `/runs`: open the trace and see node timing, tool calls and the event timeline.
6. With no Slack/GitHub credentials configured, an approved Slack or GitHub test returns
   `SLACK_NOT_CONFIGURED` / `GITHUB_NOT_CONFIGURED`. Nothing is sent anywhere.
7. `/evaluations`: create a dataset from the prefilled JSON, run it, and see one case pass and
   one fail with `missing: refunded`. Publish a changed workflow and run again to compare.
8. `/templates`: import "Shop order assistant", open the draft from `/workflows`, publish it,
   then click "Open chat". Ask "Where is order 1001?" and the timeline shows
   `orders.lookup` (the real HTTP call to `order-service`), the condition routing to `true`,
   and an LLM answer. Ask "Where is order 9999?" and it routes to `false`, calls
   `support.create_handoff`, and the reply mentions the ticket id.
9. Confirm the ticket is real: `curl -H "Authorization: Bearer <ORDER_SERVICE_TOKEN>"
   http://localhost:8200/handoffs` lists it with a `HND-` id.

## Known limitations

- No user authentication, workspaces or multi-tenant isolation. API keys and the admin token
  are the only access controls.
- The sandbox shares a Docker network with the other services. CPU, memory, file size, output
  and time are limited; outbound network from sandboxed code is not blocked by the executor.
- The shop order assistant talks to a bundled demo service, not a real shop. It has no product
  catalogue, returns seeded orders 1001-1003, and stores tickets in SQLite. The LLM in chat is
  the deterministic mock unless you configure a provider key, so its wording is not real model
  output even though the tool calls and handoff are real.
- Slack and GitHub tools have never been exercised against a real webhook or repository in this
  environment: no credentials were provided. Tests use a local HTTP server and assert the exact
  request path, body and headers; live behavior is unverified.
- `github.create_comment` only comments. It does not create branches, commits or pull requests.
- OpenAI and Anthropic adapters are unit tested at the translation layer only. No live call was
  verified here; costs and rate limits are untested.
- Token usage and cost remain `null`/unavailable unless a provider reports usage. No pricing
  table exists.
- Evaluations run inline in the API request, not in the worker; 25 cases and 30 s per case are
  the hard limits. Large datasets need queueing.
- The LLM judge is implemented but has not been exercised against a live provider here. With
  the mock provider it is reported as skipped.
- WebSocket streaming exists at \/api/v1/runs/{id}/ws\ (ordered events, \lastEventId\ reconnect) and the builder run panel uses it; the chat page still streams over SSE.
- The Playwright E2E test passed against the local compose stack. The CI `e2e` job is written but
  has not been executed on GitHub Actions yet.
- The clinic template lists demo slots and asks for confirmation; it never books.
- The code review template needs a GitHub token and an approval; it posts a comment only.
- Deployed on Vercel (web), Railway (api, worker, Postgres, Redis, order-service), and Hostinger Ubuntu VPS (Docker Compose + Nginx). Single-request latency is measured with \scripts/bench_runs.py\; load, concurrency and cost benchmarks are not run.
- The embedding model is deterministic lexical hashing, not semantic.

## Roadmap

P0-P10 are complete: foundation, compiler, queue/SSE, canvas, tools, sessions, versions,
observability, sandbox, approvals, evaluations, templates and the Playwright E2E flow.

## How this maps to common job requirements

Evidence is a file path or a test that exists today. Anything marked planned is not built.

| Requirement | Evidence in this repo | Status |
| --- | --- | --- |
| React + Next.js App Router | `apps/web/app`, production build passes | Built |
| TypeScript with strict typing | `apps/web/tsconfig.json`, `npm run typecheck` | Built |
| Shared contracts across stack | `packages/shared-schema/src/workflow.ts`, `packages/shared-schema/python/src/agentforge_schema/workflow.py` | Built |
| Zod / Pydantic validation | fixture parity suites on both sides | Built |
| FastAPI async APIs | `apps/api/app/api/routes`, `tests/test_api_workflows.py` | Built |
| LangGraph agent orchestration | `app/compiler/compiler.py`, `tests/test_compiler.py` | Built |
| LLM tool calling, provider-agnostic | `app/llm/{base,mock,openai,anthropic}.py`, translation tests | Built (translation only; no live call) |
| Tool registry with input validation | `packages/engine/src/agentforge_engine/tools/registry.py`, `tests/test_tools.py` | Built (11 tools) |
| Safe user-supplied expressions | `packages/engine/src/agentforge_engine/compiler/expressions.py`, rejection tests | Built |
| Step/timeout/loop guards | `packages/engine/src/agentforge_engine/compiler/nodes.py`, `runner.py`, limit tests | Built |
| SQLAlchemy 2 async + Alembic | `apps/api/app/models`, `apps/api/alembic/versions` | Built |
| PostgreSQL + JSONB constraints | check constraint verified in a live database | Built |
| Docker Compose multi-service | `docker-compose.yml`, images built and run locally | Built |
| Sandboxed code execution | `apps/sandbox/sandbox/executor.py`, `tests/test_executor.py`, live `code.execute` run | Built |
| Approval-gated external actions | `tools/registry.py` `ApprovalRequired`, `tests/test_integrations.py`, live `APPROVAL_REQUIRED` run | Built |
| Slack/GitHub integrations | `tools/slack.py`, `tools/github.py`, local HTTP boundary tests | Built (no live credentials tested) |
| Third-party HTTP integration end to end | `apps/order-service`, `tools/orders.py`, `tests/test_orders_tool.py`, live chat run with handoff | Built (bundled demo service) |
| Redis queue + SSE streaming | `packages/engine/src/agentforge_engine/{queue,jobs}.py`, `apps/api/app/api/routes/runs.py` | Built |
| Sessions and pgvector retrieval | `apps/api/app/models/session.py`, `documents.py`, `tests/test_api_documents.py` | Built |
| Versions, publishing, rollback | `apps/api/app/api/routes/workflow_versions.py`, `apps/web/app/workflows/page.tsx` | Built |
| Run history and trace timeline | `packages/engine/src/agentforge_engine/history.py`, `apps/web/app/runs/page.tsx` | Built |
| React Flow canvas | `apps/web/components/builder`, Vitest store/validation tests | Built |
| CI with services | `.github/workflows/ci.yml` (written, not yet run on GitHub) | Written |
| Testing discipline | 360 tests across eight suites plus two Playwright E2E tests | Built |
| Secret hygiene | env-based keys, `redact_text`, server-only webhook/token, approval gate | Built |
| Evaluation datasets and regression comparison | `apps/api/app/services/evaluations.py`, `packages/engine/src/agentforge_engine/evaluation.py`, `apps/web/app/evaluations` | Built |
| Five use-case templates | `packages/engine/src/agentforge_engine/templates.py`, `apps/api/app/api/routes/templates.py`, `apps/web/app/templates` | Built (C and E need configuration) |
| Playwright E2E | `apps/web/e2e/templates.spec.ts`, `apps/web/e2e/shop-chat.spec.ts`, `.github/workflows/ci.yml` e2e job | 2 passing locally; CI job written but not yet executed on GitHub |
| Auth and workspaces | - | Not implemented |

## Deployment notes

Targets are Vercel (web) and Railway (api, worker, Postgres, Redis). **Nothing has been
deployed**: no Vercel project, Railway service or public URL exists for this repository, so no
deployment result is claimed.

### Vercel (web)

1. Import the repository and set the project root to `apps/web`.
2. Build command `npm run build --workspace @agentforge/web`; install command `npm ci`.
3. Set `NEXT_PUBLIC_API_BASE_URL` to the public Railway API URL. It is read at build time.
4. Deploy. Expect a CORS failure until the API's allowed origin includes the Vercel domain.

### Railway (api, worker, postgres, redis)

1. Create a project with the `pgvector/pgvector:pg16` and `redis:7-alpine` images.
2. API service: build from `apps/api/Dockerfile`, run `alembic upgrade head` as a release step,
   expose port 8000, and set `DATABASE_URL`, `REDIS_URL`, `APP_ENV=production` plus provider keys.
3. Worker service: same image with `python -m app.worker` (see `docker-compose.yml`), same env.
4. Sandbox service: `apps/sandbox/Dockerfile`, `SANDBOX_SHARED_TOKEN` shared with the worker.
5. Set the web origin in the API CORS settings before opening the UI.

Known blockers for a real deployment: there is no authentication or workspace isolation, so a
public API would be open; and `SANDBOX_SHARED_TOKEN` must be generated per environment.

### P12 - multi-agent, WebSocket, browser tool, Plan-and-Execute, benchmarks, cloud deploy
- `sub_agent` node compiles: the parent LLM node sees each child agent as a tool
  (`agent.<name>`), the child runs its own bounded ReAct loop, and its result returns as a tool
  result. Missing config is rejected and the per-child step limit is enforced.
- WebSocket: `GET /api/v1/runs/{id}/ws` streams the same typed events as SSE from the same
  event store and accepts `lastEventId` for reconnect. The builder run panel uses it; the chat
  page still uses SSE.
- `plan_execute` pattern alongside `react`: the LLM emits a JSON plan, the runner executes the
  steps in order, and a synthesizer produces the final answer.
- `browser.inspect`: runs in a separate `browser-sandbox` container (768 MB, Playwright), never
  inside the API. Loopback, private ranges, link-local/metadata addresses and non-http(s)
  schemes are rejected; `page.route` re-checks every request so a redirect to a private host is
  blocked. The route guard is unit-tested; a live 302 hop through the real browser is not.
- `scripts/bench_runs.py` measures single-request latency against a running stack and reports
  `min`, `median_ms`, `max`; `p95_ms` is only emitted when `samples >= 20`.
- Tests: engine **160 passed**, API **90 passed**. API tests run against an isolated
  `REDIS_URL` (DB 15) so the worker does not consume test jobs.
- Deployed: Vercel (`https://agentforge-web-blond.vercel.app`) for `apps/web`, Railway
  (`api`, `worker`, `Postgres`, `Redis`, `order-service`) for the backend, and Hostinger Ubuntu
  VPS (Docker Compose + Nginx HTTPS) for the full stack including `browser-sandbox`.

Measured on 2026-12-19 on the VPS:

| Workload | n | min | median | max |
| --- | --- | --- | --- | --- |
| MockLLM (engine + Redis + Postgres + worker) | 20 | 125.7 ms | 130.2 ms | 228.1 ms |
| Live Gemini, same stack | 5 | 1062.6 ms | 1263.4 ms | 2935.9 ms |

`n=5` is too small for a p95, so no p95 is claimed for the live provider.

Not verified: a live 302 redirect through the real browser, load/concurrency behaviour, and cost
per run.
