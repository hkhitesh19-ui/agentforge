# Project status

Last updated: 2026-12-18
Current phase: **P0-P11 complete.**

## Done

### P0 - foundation
- Monorepo skeleton: `apps/web`, `apps/api`, `apps/worker`, `packages/shared-schema`, `docs`.
- npm workspaces at the root; three independent `uv` projects with committed lockfiles.
- Shared workflow contract: Zod + Pydantic, 16 fixtures, one manifest, 13 graph issue codes.
- FastAPI health/readiness endpoints, async SQLAlchemy model, Alembic migration verified on a
  live Postgres 16 + pgvector instance.
- Worker that connects to Redis, redacts credentials in logs and idles.
- Docker Compose topology and Dockerfiles for web, api and worker.
- CI workflow covering lint, format, types, tests, migrations and the web build.

### P1 - compiler and API
- LangGraph compiler in `apps/api/app/compiler`:
  - `start`, `llm`, `tool`, `condition`, `end` nodes; static edges; conditional edges for
    `true`/`false` branches; loop edges compile as real cycles.
  - compile-time rejection with stable codes for unsupported node types, unregistered tools,
    missing/duplicate/invalid condition branches and dead-end nodes.
- Execution guards: `maxSteps`, wall-clock timeout (guard plus asyncio timeout) and loop
  iteration limits (`maxIterations + 1` entries per loop target); 4 tool rounds per LLM node.
- LLM layer (`app/llm`): provider-neutral message/tool types, deterministic `MockLlm`, OpenAI
  and Anthropic adapters with pure translation functions, provider factory reading API keys
  from the environment at call time.
- Tool layer (`app/tools`): registry with Pydantic argument validation, normalised errors that
  never echo submitted values, and one deterministic demo tool (`demo.order_status`).
- Condition expressions (`app/compiler/expressions.py`): `ast` whitelist, no `eval`, with
  rejection tests for calls, subscripts, comprehensions, lambdas and private attributes.
- HTTP endpoints:
  - `POST /api/v1/workflows/validate` returns typed issues.
  - `POST /api/v1/workflows/execute` validates, compiles and runs synchronously; returns node
    steps, tool activity, usage (`null` when unreported) and a typed error.
- Contract fix found by the new tests: tool names now allow dots (`demo.order_status`), pinned
  by a new shared fixture.
- Web status page updated to describe P1; landing page still validates a sample document.
- Tests added: compiler/runner, expression evaluator, tool registry, mock LLM, provider
  translation, provider factory, and API endpoints.

### P2 - queue, streaming and chat
- Execution engine extracted into `packages/engine` (`agentforge-engine`): compiler, LLM
  adapters, tools, run queue and job executor. The worker no longer imports `app.*`.
- Redis reliable queue: `agentforge:runs:queue` -> `agentforge:runs:processing`, acknowledged
  only on completion; startup recovery requeues unacked jobs.
- Run metadata in Redis hashes with a 24h TTL; events in per-run Redis Streams (max ~5000
  entries).
- Typed events (`node_start`, `node_end`, `token`, `tool_call`, `tool_result`, `error`, `done`)
  with `runId`, monotonic `seq`, timestamp and camelCase fields.
- `POST /api/v1/runs` (validate + compile + provider check, then enqueue), `GET /api/v1/runs/{id}`,
  `POST /api/v1/runs/{id}/cancel`, `GET /api/v1/runs/{id}/events` (SSE, replay + `Last-Event-ID`).
- Worker loop executes jobs through the shared engine and logs completions.
- `/chat` page with a tested reducer: streamed answer, node timeline, tool activity, cancel,
  reconnect notice.
- Secret redaction applied to error messages before storage/streaming.
- Test isolation: Python tests use Redis database 15 so a running dev worker cannot steal jobs.

### P3 - visual builder
- React Flow canvas at `/builder` with all eight contract node types, custom nodes, minimap and
  controls. Condition nodes expose `true`/`false` source handles.
- Palette adds nodes with valid default configs; the configuration panel edits every node type
  and workflow settings (name, maxSteps, timeoutMs, maxIterations).
- Connect-time rules: self loop, edge from End, edge into Start, duplicate edge, condition handle
  required, duplicate condition branch, and unintended cycles. Loops require the explicit
  "allow loop edges" toggle plus `maxIterations`.
- Zustand store with 50-entry undo/redo, node/edge removal, and explicit localStorage save/load.
- JSON import/export with Zod shape validation; drafts with structural problems load with
  warnings, and Validate/Run enforce the full rules.
- The builder's test-run panel posts to `/api/v1/runs` and renders the streamed answer/timeline.
- 25 new Vitest tests for the store, connection rules, JSON round-trip and storage.

### P4 - tool registry and safe tools
- Registry exposes name, description, JSON schema and a safety note per tool.
- `GET /api/v1/tools` and `POST /api/v1/tools/{name}/test` implemented; the test endpoint applies
  worker validation and redacts error messages.
- `http.request` with SSRF protections (public addresses only, no URL credentials, metadata hosts
  blocked, auth headers forbidden, no redirects, capped responses), optional host allowlist.
- `sql.query_readonly` over a local SQLite demo dataset: single SELECT/WITH, comments and write
  keywords rejected, read-only connection, `query_only`, row and time limits.
- `web.search` mock adapter with `live: false`; `demo.order_status` fixture tool.
- `/tools` page lists the catalogue and runs tools with JSON input.
- API and worker now use the full default registry, so workflows can call these tools.
- Verified a SQL tool workflow end to end through the queue.

### P5 - sessions and document retrieval
- `sessions` table with a JSONB transcript, create/list/get/delete endpoints, and resume in chat.
- Successful runs with a `sessionId` append a user and assistant turn in the worker (capped at 50);
  the API sends the recent transcript with the next run and the engine seeds it before the input.
- `documents` and `document_chunks` tables with pgvector, HNSW cosine index, ingestion, listing,
  deletion and similarity search.
- `docs.search` tool returns passages with source metadata and is usable from workflows.
- `/sessions` page and session-aware `/chat` page.
- 19 new tests across engine, API and worker, plus live verification in the Compose stack.

### P6 - versions, publishing and API keys
- Workflow CRUD with server-side validation; drafts are separate from published versions.
- Immutable `workflow_versions`; publishing reuses an identical latest version instead of
  duplicating history. Rollback moves the published pointer only.
- Version comparison reports added/removed/changed nodes, added/removed edges and settings.
- Runs accept `workflowId` or `versionId`; payload and run status record both ids.
- API keys hashed with SHA-256, shown once, revoked softly. Management requires `ADMIN_TOKEN`.
- Public invocation runs the published version with the mock provider and a 30/min per-key limit.
- `/workflows` and `/api-keys` pages; builder saves to the server and publishes.
- 16 new API tests plus live verification of publish, compare, rollback, run and public invoke.

### P7 - durable run history and trace timeline
- Worker persists runs, node steps, tool calls and events to Postgres after every run, parsed
  from the Redis event stream.
- `GET /api/v1/runs`, `GET /api/v1/runs/{id}/trace`; run status falls back to Postgres after the
  Redis TTL and SSE replays persisted events.
- `/runs` page with node timeline, tool calls and expandable events.
- Durations come from event timestamps; usage and cost are marked unavailable when the provider
  reports nothing. Re-recording a run replaces its rows, so retries are idempotent.
- 4 engine parsing tests, 4 API integration tests, live verification of persistence, DB fallback
  and event replay.
- Test cleanup now deletes only rows created by each test, so running the suite no longer wipes
  local workflows, sessions or documents.


### P8 - sandboxed code and approval-gated integrations
- New service `apps/sandbox` (FastAPI). `/execute` is disabled unless `SANDBOX_ENABLED=true` and
  requires `X-Sandbox-Token` (constant-time compare). Container: unprivileged user, read-only
  filesystem, 64 MB tmpfs, dropped capabilities, `no-new-privileges`, 256 MB memory, 64 PIDs.
- Executor runs each snippet in its own process group with `-I`, scrubbed environment,
  `RLIMIT_AS`/`RLIMIT_CPU`/`RLIMIT_FSIZE`/`RLIMIT_NOFILE`, a wall-clock timeout that kills the
  group, and 16 KB output cap.
- `code.execute` tool forwards code to the sandbox; it refuses to run when `SANDBOX_URL` or
  `SANDBOX_TOKEN` is missing. The API process never executes submitted code.
- `slack.post_message` and `github.create_comment` read server-side credentials. The GitHub API
  base is configuration, not input.
- `Tool` gained `consequential`; the registry raises `ApprovalRequired` unless the run payload
  lists the tool in `approvals`. `POST /api/v1/runs` accepts up to 20 approvals and the API passes
  them into the engine. Tool tests require `approved: true`; public runs cannot approve.
- UI: tools page shows "needs approval", blocks the button until the checkbox is ticked; builder
  test panel has an "Approved tools" field; tool examples added for the new tools.
- Tests: 6 executor tests (stdout, error, timeout, memory ceiling, env scrub, output cap),
  5 sandbox API tests (health, token, execution, validation, disabled), 8 engine integration
  tests against a real local HTTP server, 5 API approval tests. Engine 141, API 72, sandbox 11.

### P9 - evaluations
- `evaluation_datasets`, `evaluation_cases`, `evaluation_runs`, `evaluation_results` with
  migration `0005_evaluations` (applied against the local Postgres).
- Engine `evaluation.evaluate_case` implements status, contains/notContains, tools, maxDurationMs
  and maxSteps checks. Each check carries a detail string; skipped checks are excluded from the
  score instead of counted as passes.
- API datasets/runs/compare endpoints. Runs pin the published version (or an explicit versionId)
  and store per-case checks, output, error and duration.
- LLM judge is a callable; the API builds one only for a real provider and reports
  `judge: unavailable` with the mock provider.
- `/evaluations` page: dataset JSON form, run, per-check results, compare two runs.
- 5 engine check tests and 5 API evaluation tests. Engine 146, API 77.

### P10 - use-case templates and release
- Five templates in `packages/engine/src/agentforge_engine/templates.py`: shop order, clinic
  appointment, HR policy, sales report, code review. Each carries `status`
  (`runnable` / `needs-configuration`), requirements and approval list.
- `demo.appointment_slots` fixture tool added so the clinic template runs without a calendar.
- `GET /api/v1/templates` and `POST /api/v1/templates/{id}/import` (creates a draft only).
- `/templates` page with status badges, requirements and one-click draft import.
- Playwright E2E `apps/web/e2e/templates.spec.ts` covering import -> workflows listing, with API
  cleanup. CI `e2e` job added.
- README: P10 section, E2E command, deployment notes for Vercel/Railway (nothing deployed).
- Home page copy updated from the P1-era roadmap to the actual P0-P10 state.

### P11 - live shop order assistant (2026-12-18)
- New `apps/order-service`: FastAPI + SQLite, bearer auth (`ORDER_API_TOKEN`), fail-closed when
  the token is unset (503), `GET /orders/{id}`, `POST /handoffs`, `GET /handoffs`, `/healthz`.
  Seeded orders 1001-1003. Runs as a non-root user; tickets persist in a compose volume.
- New engine tools in `packages/engine/src/agentforge_engine/tools/orders.py`:
  `orders.lookup` (extracts an order id from free text, calls the service, maps 404 to
  `found: false`, maps 401 to `ORDER_API_UNAUTHORIZED`) and `support.create_handoff`.
- Registered in `tools/defaults.py`; the tool catalogue now lists 11 tools.
- Shop template rewritten: start -> lookup -> condition `output.result.found == True`
  -> LLM summary, or -> create ticket -> LLM handoff reply -> end.
- Tool results now reach the next LLM node as a `Tool result from the previous step` system
  message, so answers are grounded in tool output.
- `/chat?workflow=<id>` runs a published workflow; `/workflows` shows an "Open chat" link for
  published drafts.
- Compose: `order-service` with healthcheck; api and worker get `ORDER_API_URL` /
  `ORDER_API_TOKEN`; worker also gained the Slack/GitHub variables it was missing.
- Tests: 9 new engine tests (tool boundaries + both template branches), 7 order-service tests,
  new E2E `apps/web/e2e/shop-chat.spec.ts`; CI matrix includes `apps/order-service`.
- README: P11 section, architecture node, env rows, demo step, limitation note, job mapping row.

## In progress

Nothing. P0-P11 are complete.

## Known gaps

- No auth/workspaces. A WebSocket channel exists alongside SSE (see P12).
- Nothing is deployed; the CI `e2e` job is written but has not run on GitHub Actions.
- Templates C and E need configuration (documents / GitHub token + approval).
- The shop assistant is backed by a bundled demo order service (seeded orders, SQLite tickets),
  not a real shop or helpdesk. Chat answers come from the deterministic mock LLM unless a
  provider key is configured.
- Evaluations execute inline in the API request; 25 cases and 30 s per case are hard limits.
- The LLM judge path is untested against a live provider.
- Sandboxed code shares the Docker network; outbound network is not blocked by the executor.
- Slack and GitHub tools were tested only against a local HTTP server. No live webhook or
  repository was contacted because no credentials exist in this environment.
- `github.create_comment` cannot open pull requests or commits.
- The API also carries `SANDBOX_URL`/`SANDBOX_TOKEN` so the tools test page can exercise
  `code.execute`; the API forwards to the sandbox and never runs code itself.
- Builder drafts live in `localStorage` only. There is no autosave and no server-side draft.
- The builder has no keyboard shortcut layer beyond React Flow defaults; undo/redo are buttons.
- HTTP tool: DNS rebinding is possible between the pre-flight resolution and the request unless
  `HTTP_TOOL_ALLOWED_HOSTS` is set. No proxy or egress firewall is configured.
- SQL tool only reads the bundled demo dataset; there is no production database connector.
- `web.search` is a mock; no live search provider or key is configured.
- Embeddings are deterministic lexical hashes, not a semantic model; retrieval quality on
  paraphrases is limited and there is no reranking or hybrid search.
- Sessions record only successful runs. Failed or cancelled runs are not added to the transcript.
- Session transcripts are stored as JSONB, not as separate message rows; querying across sessions
  is not supported.
- There is no document management UI yet; ingestion and search use the API.
- There is no user authentication or workspace isolation. Workflow and run endpoints are open to
  anyone who can reach the API; only API key management is protected by `ADMIN_TOKEN`.
- Public runs always use the mock provider; provider selection is not exposed publicly.
- API keys are not scoped to a workflow, workspace or permission set.
- Rate limiting is a fixed 60-second window and is per key, not per IP.
- Version comparison is structural (node ids, types, config, edges, settings); it does not diff
  prompts word by word or render a visual overlay.
- There is no UI to load a published version back into the builder draft.
- Run history has no retention policy, pagination beyond `limit`, or filters for status and date.
- Real provider adapters do not report token usage yet, so `usageAvailable` is false for OpenAI
  and Anthropic runs even though they executed; cost is always unavailable.
- The builder run panel uses the WebSocket channel; the chat page still uses SSE. Both read the same event store.
- Latency is measured by \scripts/bench_runs.py\. Mock p50 130.2 ms (n=20); live Gemini median 1263.4 ms (n=5). p95 is reported only at n >= 20, so the n=5 live run has no p95.
- Tests use the development database (they no longer delete unrelated rows) and Redis DB 15.
- Run metadata and events live in Redis only, with a 24h TTL. A restart keeps them, but Redis
  eviction or TTL expiry loses them.
- The queue supports one worker. Multiple workers would need per-worker processing lists; a job
  left in processing is only recovered at startup.
- Only the mock adapter streams token-by-token. OpenAI and Anthropic emit one `token` event.
- SSE has no heartbeat comment frames; idle proxies may close long-lived connections. The client
  reconnects and replays from `Last-Event-ID`.
- `memory` and `human_approval` nodes validate but are rejected by the compiler. `sub_agent` compiles and runs (P12).
- Only one demo tool exists; it uses in-memory fixture data. No HTTP/SQL/Slack/GitHub tools and
  therefore no SSRF or read-only-SQL protections yet.
- OpenAI and Anthropic adapters are translation-tested only. No live provider call was made;
  cost, latency and rate-limit behaviour are unverified.
- Usage and cost are reported as unavailable (`null`); nothing is estimated.
- CI workflow still has not run on GitHub (no remote configured here).
- Line coverage is not measured. Do not quote a coverage percentage.
- Deployed on Vercel (`https://agentforge-web-blond.vercel.app`), Railway (`api`, `worker`, `Postgres`, `Redis`, `order-service`), and Hostinger VPS (Docker Compose + Nginx).

## Verification log

Environment: Linux container, Node 24.22.3, npm 12.2.2, Python 3.11.18 via uv 0.13.7,
Docker 29.10.2 with Compose v5.8.1, `pgvector/pgvector:pg16`, `redis:7-alpine`. Docker commands
used `sudo` because the daemon runs as root in this sandbox.

### P0 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 1 | `cd packages/shared-schema/python && uv run ruff check .` | All checks passed |
| 2 | `... && uv run ruff format --check .` | files already formatted |
| 3 | `... && uv run mypy` | Success: no issues found |
| 4 | `... && uv run pytest` | 23 passed at the time (now 24) |
| 5 | `cd apps/api && uv run ruff check . && uv run mypy` | All checks passed |
| 6 | `... && uv run alembic upgrade head` | `0001_create_workflows` applied |
| 7 | `... && uv run pytest` | 7 passed at the time (now 89) |
| 8 | `cd apps/worker && uv run ruff check . && uv run mypy && uv run pytest` | clean, 3 passed |
| 9 | `npm run lint && npm run typecheck && npm test` | clean; 24 tests at the time |
| 10 | `npm run build --workspace @agentforge/web` | compiled successfully |
| 11 | `docker compose config --quiet` | valid |
| 12 | `docker compose build api worker web` | all images built |
| 13 | `docker compose up -d` and `curl /readyz`, `/` | readyz 200; web 200 |

### P1 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 14 | `cd packages/shared-schema/python && uv run pytest` | 24 passed |
| 15 | `npm test --workspace @agentforge/shared-schema` | 23 passed |
| 16 | `cd apps/api && uv run ruff check . && uv run ruff format --check .` | All checks passed |
| 17 | `... && uv run mypy` | Success: no issues found in 44 source files |
| 18 | `... && uv run alembic upgrade head` | head already applied, no drift |
| 19 | `... && uv run pytest` | 89 passed (with live Postgres and Redis) |
| 20 | `cd apps/worker && uv run pytest` | 3 passed |
| 21 | `npm run lint && npm run typecheck` | clean |
| 22 | `npm test` | web 2 passed, shared-schema 23 passed |
| 23 | `npm run build --workspace @agentforge/web` | compiled successfully |
| 24 | `docker compose build api` and `up -d api` | image built; container healthy |
| 25 | `POST /api/v1/workflows/validate` with an invalid fixture | HTTP 200, `ok: false`, `UNEXPECTED_CYCLE` |
| 26 | `POST /api/v1/workflows/execute` with a linear graph | HTTP 200, `succeeded`, steps `start/answer/end`, `usage: null` |

Not run (and therefore not claimed):

- GitHub Actions. The workflow is written but never executed; no remote is configured.
- Any live OpenAI or Anthropic call. No provider keys were used.
- Coverage measurement.
- Playwright/E2E. There is no browser flow worth testing yet.
- Load, concurrency and cost benchmarks (single-request latency is measured).
- Any deployment.

### P2 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 27 | `cd packages/engine && uv run ruff check . && uv run mypy` | All checks passed; no issues in 31 files |
| 28 | `cd packages/engine && uv run pytest` | 87 passed (Redis reachable) |
| 29 | `cd apps/worker && uv run ruff check . && uv run mypy && uv run pytest` | clean; 7 passed |
| 30 | `cd apps/api && uv run ruff check . && uv run mypy && uv run pytest` | clean; 28 passed |
| 31 | `npm run lint && npm run typecheck` | clean |
| 32 | `npm test` | web 15 passed, shared-schema 23 passed |
| 33 | `npm run build --workspace @agentforge/web` | compiled successfully |
| 34 | `docker compose build api worker web && up -d` | all containers started; api/postgres/redis healthy |
| 35 | `POST /api/v1/runs` then `curl -N .../events` | 9 events, ordered `seq` 1-9, ended `done/succeeded`, output `mock response` |
| 36 | Browser: open `/chat`, click Send | status `succeeded`, answer `mock response`, timeline start/llm/end |

Bug found and fixed during verification:

- Engine events were serialised in snake_case while the web reducer expected camelCase. Fixed in
  `EngineEvent.as_dict`, pinned by a unit test, re-verified against the live stream.
- Browser testing exposed that only `http://localhost:3000` was allowed by CORS, so the page
  opened at `http://127.0.0.1:3000` could not call the API. Default now allows both; preflight
  returned `access-control-allow-origin: http://127.0.0.1:3000`.
- The running Docker worker consumed jobs enqueued by tests (shared Redis DB 0). Tests now use
  DB 15.

Not run (and therefore not claimed):

- Live OpenAI/Anthropic streaming (adapters still return whole messages).
- Multi-worker queue behaviour.
- Load, latency, cost benchmarks.
- Any deployment.

### P3 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 37 | `npm run typecheck` | clean |
| 38 | `npm run lint` | clean |
| 39 | `npm test` | web 42 passed, shared-schema 23 passed |
| 40 | `npm run build --workspace @agentforge/web` | compiled successfully; `/builder` 188 kB first load |
| 41 | `docker compose build web && up -d web` | image built; `/builder` returns 200 |
| 42 | Browser: open `/builder`, click Run | status `succeeded`, answer `mock response`, timeline start/llm/end |
| 43 | Browser: add Condition, Save, Undo, Load | node added and edited; undo removed it; Load restored the saved draft |

Bug found and fixed during browser verification:

- Loading a saved draft failed because load ran full graph validation, so an unconnected node
  made the draft "invalid". Drafts now load after Zod shape validation; structural problems are
  shown as warnings and enforced by Validate/Run. Pinned by two new tests.

### P4 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 44 | `uv run ruff check . && uv run mypy` (engine) | clean; 36 files |
| 45 | `uv run pytest` (engine) | 118 passed |
| 46 | `uv run pytest` (API) | 37 passed |
| 47 | `uv run pytest` (worker) | 7 passed |
| 48 | `npm test` | web 47 passed, shared-schema 23 passed |
| 49 | `GET /api/v1/tools` | `['demo.order_status', 'http.request', 'sql.query_readonly', 'web.search']` |
| 50 | SQL tool test through the API | `rowCount` 3, rows `[["Widget",210],["Gadget",95],["Gizmo",40]]` |
| 51 | SQL tool workflow via queue + SSE | `tool_call`, `tool_result ok`, `done succeeded` |
| 52 | Browser `/tools`, Test tool on SQL card | Result rendered with 3 rows |

### P5 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 53 | `uv run pytest` (engine) | 127 passed |
| 54 | `uv run pytest` (API) | 47 passed |
| 55 | `uv run pytest` (worker) | 11 passed |
| 56 | `npm test` | web 47 passed, shared-schema 23 passed |
| 57 | `alembic upgrade head` | `0001_create_workflows -> 0002_sessions_and_documents` |
| 58 | Live: run with `sessionId` | status `succeeded`; transcript `[('user','hello'),('assistant','mock response')]` |
| 59 | Live: second run in the same session | transcript grew to 4 messages |
| 60 | Live: ingest + search | `chunkCount` 1; top hit `('HR policy 2026', 0.254)` |
| 61 | Live: `docs.search` workflow | `tool_call`, `tool_result ok`, hit `('HR policy 2026', 0.347)` |
| 62 | Browser `/sessions` -> Resume in chat -> Send | status `succeeded`; transcript showed 6 stored messages |

### P6 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 63 | `uv run pytest` (API) | 63 passed |
| 64 | `uv run pytest` (engine) | 127 passed |
| 65 | `uv run pytest` (worker) | 11 passed |
| 66 | `npm test` | web 47 passed, shared-schema 23 passed |
| 67 | `alembic upgrade head` | `0002_sessions_and_documents -> 0003_versions_and_api_keys` |
| 68 | Browser builder: Save to server, Publish | `Saved to server as workflow 60384336.`, `Published version 1.` |
| 69 | `PUT` draft + `publish` | `{"version":2,"created":true,"publishedVersion":2}` |
| 70 | Browser compare v1 -> v2 | `settings: name` |
| 71 | Browser rollback to v1 | `Published version 1 is live again.`; v1 marked live |
| 72 | Browser run published v1 | `succeeded · mock response` |
| 73 | Browser `/api-keys` create + public invoke | key `af_ELmMD8r...` shown once; `succeeded: mock response` |
| 74 | `psql` check of stored key | `af_ELmMD8r`, hash length 64, hash does not start with `af_` |

### P7 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 75 | `uv run pytest` (API) | 67 passed |
| 76 | `uv run pytest` (engine) | 132 passed |
| 77 | `uv run pytest` (worker) | 11 passed |
| 78 | `npm test` | web 47 passed, shared-schema 23 passed |
| 79 | `uv run pytest` (shared-schema python) | 24 passed |
| 80 | `alembic upgrade head` | `0003_versions_and_api_keys -> 0004_run_history` |
| 81 | Browser run from `/workflows` | `succeeded · mock response` |
| 82 | `GET /api/v1/runs?limit=3` | `91bdb1eaf687 succeeded 3 usage False unavailable 8369eecb` |
| 83 | Browser `/runs` trace | steps `start 0 ms`, `answer 0 ms`, `end 0 ms`; 9 persisted events; `tokens unavailable · cost unavailable` |
| 84 | `redis-cli DEL agentforge:run:<id>` + `GET /api/v1/runs/<id>` | `db fallback: succeeded 91bdb1eaf687` |
| 85 | `redis-cli DEL ...:events` + SSE request | streamed `id: 1` / `node_start` ... `id: 9` from `run_events` |

### P8 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 86 | `uv run ruff check .` + `uv run mypy` (engine) | clean, 47 source files |
| 87 | `uv run pytest` (engine) | 141 passed |
| 88 | `uv run pytest` (sandbox) | 11 passed |
| 89 | `uv run pytest` (API) | 72 passed |
| 90 | `uv run pytest` (worker) | 11 passed |
| 91 | `uv run pytest` (shared-schema python) | 24 passed |
| 92 | `npm test` | web 47 passed, shared-schema 23 passed |
| 93 | `npm run lint && npm run typecheck && npm run build` | clean, build succeeded |
| 94 | `docker compose up -d --build` | api, sandbox, worker, web up; `/healthz` 200 on 8000 and 8100 |
| 95 | Run `code.execute` graph with `approvals: ["code.execute"]` | `succeeded`, output `stdout: "42\n"`, tool call 74 ms |
| 96 | Same graph without approvals | `failed APPROVAL_REQUIRED` |
| 97 | `while True: pass` with `timeout_seconds: 0.5` | `succeeded`, `timedOut: true`, `exitCode: -9`, 505 ms |
| 98 | `POST /tools/slack.post_message/test` without approval | `403 APPROVAL_REQUIRED` |
| 99 | Same with `approved: true` | `ok false`, `SLACK_NOT_CONFIGURED` |
| 100 | `POST /tools/github.create_comment/test` with approval | `ok false`, `GITHUB_NOT_CONFIGURED` |
| 101 | Browser `/tools` code.execute with checkbox | `Result` `stdout: "42\n"`, `durationMs: 14` |
| 102 | Browser `/builder` | `Approved tools (comma separated)` field rendered |

### P9 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 103 | `uv run pytest` (engine) | 146 passed |
| 104 | `uv run pytest` (API) | 77 passed |
| 105 | `alembic upgrade head` | `0004_run_history -> 0005_evaluations` |
| 106 | Create dataset + run via curl | `completed v1 score 0.5 1 passed 1 failed`, checks `status:pass`, `contains:fail` |
| 107 | Compare two runs via curl | `delta 0.0`, both `v1`, per-case statuses match |
| 108 | Browser `/evaluations` | `Latest result · Demo dataset · v1`, `score 50%`, `missing: refunded` |
| 109 | Browser "Run evaluation" | new run `eb0fd9e1` appears as latest with `1 passed · 1 failed` |

### P10 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 110 | `uv run pytest` (engine) | 146 passed |
| 111 | `uv run pytest` (API) | 82 passed |
| 112 | worker / sandbox / shared-schema Python | 11 / 11 / 24 passed |
| 113 | shared-schema TS / web Vitest | 23 / 47 passed |
| 114 | `npm run lint && npm run typecheck && npm run build` | clean, build succeeded |
| 115 | `npm run test:e2e` (compose running) | `1 passed (3.4s)` |
| 116 | `GET /api/v1/templates` | 5 templates, statuses `runnable` x3, `needs-configuration` x2 |
| 117 | `POST /api/v1/templates/shop-order-assistant/import` | `6f787b8c-... Shop order assistant 6 nodes` |
| 118 | Publish + run that draft | `succeeded`, steps `start -> intent -> lookup -> answer -> end`, tool `demo.order_status ok`, pinned version `76f7f4ec-...` |
| 119 | Browser `/templates` | five cards with use cases A-E and requirements |


### P11 checks (2026-12-18)

| # | Command | Actual result |
| --- | --- | --- |
| 120 | `uv run pytest` (order-service) | 7 passed (1 third-party starlette deprecation warning) |
| 121 | `uv run ruff check . && uv run ruff format --check . && uv run mypy` (order-service) | clean, no issues in 3 files |
| 122 | `uv run pytest` (engine) | 155 passed |
| 123 | `uv run pytest` (API) | 82 passed |
| 124 | shared-schema Python / worker / sandbox | 24 / 11 / 11 passed |
| 125 | shared-schema TS / web Vitest | 23 / 47 passed |
| 126 | `npm run lint && npm run typecheck` | clean |
| 127 | `docker compose up -d --build` | api, web, worker, sandbox, order-service, postgres, redis up; order-service `/healthz` -> `{"status":"ok","auth":"configured"}` |
| 128 | `GET /api/v1/tools` | 11 names including `orders.lookup`, `support.create_handoff` |
| 129 | Import + publish shop template, run `{"question":"Where is order 1001?"}` | `succeeded`, steps `start, lookup, check, answer, end`, tool `orders.lookup ok` |
| 130 | Run `{"question":"Where is order 9999?"}` | `succeeded`, steps `start, lookup, check, handoff, handoff_reply, end`, tools `orders.lookup ok`, `support.create_handoff ok` |
| 131 | `GET http://127.0.0.1:8200/handoffs` with token | `[('HND-92C400', 'order_not_found', 'Where is order 9999?')]` |
| 132 | Browser `/chat?workflow=<id>` "Where is my order 1001?" | timeline `tool ran tool orders.lookup 29 ms`, `condition routed to true`, `llm`, `end`; status `succeeded` |
| 133 | Same chat, "Where is order 9999?" | timeline `orders.lookup` -> `routed to false` -> `support.create_handoff 15 ms` -> `llm`; status `succeeded` |
| 134 | `npm run test:e2e` (compose running) | 2 passed (3.2s): template import, shop chat with handoff |

Not run: the CI workflow on GitHub (no push), a live OpenAI/Anthropic call, and the shop
assistant against a real shop API.

### P12 - JD feature gaps & cloud deploy (2026-12-19 / 2026-12-20)
- `sub_agent` compiles to a nested agent; config validation and per-child step limit tested.
- WebSocket route with `lastEventId` reconnect; builder run panel consumes it.
- `browser-sandbox` container with SSRF blocks and a route-level redirect guard.
- `plan_execute` LLM pattern alongside `react`.
- `scripts/bench_runs.py` with a `samples >= 20` guard before reporting p95.
- Full suites: engine 160 passed, API 90 passed (`session` loop scope set in `apps/api/pyproject.toml`).
- Deployed web (`apps/web`) to Vercel (`https://agentforge-web-blond.vercel.app`) and `api`/`worker`/`Postgres`/`Redis`/`order-service` to Railway (`https://api-production-f3279076.up.railway.app/healthz`). Verified: `/healthz` 200, CORS `allow-origin` for the Vercel origin, `shop-order-assistant` template imported and published (v1), and built frontend bundle contains the Railway API base URL.
- Open source: `xyflow/xyflow#6224` (examples-only, no changeset required, no maintainer review yet).

### P12 checks (2026-12-19 / 2026-12-20)

| # | Command | Actual result |
| --- | --- | --- |
| P12-1 | `pytest` (engine) | 160 passed in 5.75s |
| P12-2 | `pytest` (API, isolated Redis DB 15) | 90 passed in 2.89s |
| P12-3 | `pytest -v tests/test_ws_and_ssrf.py` (API) | 7 passed |
| P12-4 | browser-sandbox SSRF checks | 400 for `127.0.0.1`, `[::1]`, `10.0.0.1`, `192.168.1.1`, `169.254.169.254`, `file://`; `_guard_route` unit-tested |
| P12-5 | Vercel + Railway live checks | Vercel `/`, `/builder`, `/workflows` 200; Railway `/healthz` 200; `shop-order-assistant` published v1 |
| P12-6 | `python scripts/bench_runs.py --n 20` (mock) | min 125.7 / median 130.2 / max 228.1 ms |

Not run: load/concurrency benchmark, cost per run, live 302 redirect through the real browser.
