# Interview notes

Running log of what each phase built, why, and how to talk about it. Numbers here match
`docs/STATUS.md`, which records the commands that produced them.

---

## P0 - Foundation (2026-12-18)

### What was built

- A monorepo with a Next.js web app, FastAPI API, Redis-connected worker, shared schema
  package, Docker Compose topology, and CI.
- One workflow contract implemented twice: Zod on the web, Pydantic on the API, with 15 shared
  JSON fixtures and a manifest that both test suites read.
- Graph validation with 13 typed issue codes, including explicit-loop handling.
- A `workflows` table via Alembic with a JSONB graph column and a database-level check
  constraint, verified against a live Postgres 16 + pgvector instance.
- Health/readiness endpoints verified over real HTTP and inside a running container.
- 57 tests across five suites (pytest x3, Vitest x2), lint and strict type checks clean, web
  production build passing.

### Why this design

**The contract is the product's spine.** Every later phase - compiler, canvas, versions,
evaluation - reads the same JSON. Getting the contract and its validation right first avoids
rewriting the canvas and the API later.

**Two hand-written implementations plus shared fixtures.** Codegen would remove duplication but
adds a build step, generated-code review, and a new class of drift between generated and
hand-written code. Fixtures give the same safety with code a reviewer can read. If the contract
grows a lot, codegen becomes the better trade - that is a documented threshold, not a rule.

**Validation returns data, not exceptions.** The canvas needs to show all problems at once, and
the API needs to return them in a stable JSON shape. A result object with typed codes serves
both; exceptions would force both sides to parse error strings.

**Loops are opt-in.** Rather than banning cycles (too restrictive for retry loops) or allowing
them (too easy to hang an agent), a cycle requires an `isLoop` edge and `maxIterations`. The
error message tells the user exactly what to change.

**Honest placeholders.** The worker connects to Redis and logs that it has no handlers. The
sandbox profile is locked down but never started. Nothing in the README claims these execute
work. This is deliberate: it is easy to demo a fake feature, hard to defend it in an interview.

**NullPool in tests.** The first version of the DB tests was flaky: pytest-asyncio creates a new
event loop per test, while the module-level engine pool reused asyncpg connections bound to an
earlier loop. `APP_ENV=test` now selects NullPool, and the suite ran 7/7 three times in a row.
Knowing why async DB tests flake is a genuinely useful thing to be able to explain.

### Main trade-offs

| Decision | Cost | Benefit |
| --- | --- | --- |
| Two schema implementations | Rules written twice | No codegen; idiomatic code; drift caught by tests |
| Fixture manifest as the parity check | Fixtures must be maintained | Both sides tested against identical documents |
| Strict schemas (`extra="forbid"`) | Contract changes need deliberate edits | Typos and stale fields fail loudly |
| JSONB for the graph | Less relational structure | Matches the canvas document exactly; versions come later |
| Worker exists but idles | An extra process to run | Compose topology and Redis wiring are real and tested |
| NullPool for tests only | Test engine differs from prod | Deterministic tests; prod keeps pooling |
| Migrations at API startup (local) | Not ideal for prod | One-command local startup; documented as a dev convenience |

### Five likely interview questions

**1. Why implement the schema twice instead of generating one from the other?**
Because the two runtimes need idiomatic models, and a codegen pipeline is another thing to
debug. The risk of drift is handled by one fixture manifest driving both test suites: change a
rule, add a fixture, both suites fail until both sides agree. If the contract became large, I
would revisit codegen - the current size (8 node types, 13 rules) does not justify it.

**2. How do you stop an agent workflow from looping forever?**
Cycles are rejected unless the back edge is explicitly marked `isLoop` and the workflow sets
`settings.maxIterations`. That is enforced identically in Zod and Pydantic, so the canvas and
the API reject the same graphs. P1 will attach that limit to the compiled back edge, and
`settings.maxSteps` plus `timeoutMs` add execution-level guards.

**3. How do you evolve the workflow contract without breaking saved workflows?**
Each stored row keeps its `schemaVersion`. The current version is `"1"`, and parsing rejects
anything else instead of guessing. When the shape changes, I can write a migration or a
version-specific reader, and older documents stay interpretable. This is cheaper than trying to
keep every historical field optional forever.

**4. Why did your database tests flake, and how did you fix it?**
pytest-asyncio gives each test its own event loop, but the module-level SQLAlchemy engine kept
pooled asyncpg connections created on a previous loop, so some tests could not connect and were
skipped. Setting `APP_ENV=test` switches the engine to NullPool, so every connection belongs to
the current loop. The database tests also run inside an outer transaction with savepoints, so
they roll back instead of polluting the database.

**5. What security boundaries exist in P0?**
No credentials in source: everything comes from environment variables, and `.env` is ignored.
The worker redacts passwords from connection URLs before logging, with tests. The database
refuses a non-object graph through a check constraint, so a bug in application code cannot store
a malformed document. The sandbox service is defined with no network, read-only filesystem,
dropped capabilities and resource limits, but it is not wired to anything until P8 - I do not
claim code execution is isolated yet, only that the boundary is defined.

### Evidence to show

- `packages/shared-schema/fixtures/manifest.json` - the parity contract.
- `packages/shared-schema/src/validate.ts` and
  `packages/shared-schema/python/src/agentforge_schema/validate.py` - mirrored rules.
- `apps/api/tests/test_workflow_model.py` - DB round trip, constraint rejection, DB default.
- `apps/api/alembic/versions/0001_create_workflows.py` - the migration.
- `docker-compose.yml` + `docs/STATUS.md` rows 17-22 - images built, stack ran, endpoints
  answered.
- `apps/worker/worker/redact.py` + tests - secret hygiene in logs.

---

## P1 - Compiler and API (2026-12-18)

### What was built

- A compiler that turns a validated `WorkflowGraph` into a LangGraph `StateGraph`, with
  `start`, `llm`, `tool`, `condition` and `end` nodes, static edges and `true`/`false`
  conditional edges. Loop edges become real cycles.
- Compile-time rejection with stable codes for unsupported node types (`memory`,
  `human_approval`, `sub_agent`), unregistered tools, missing/duplicate/invalid condition
  branches and dead-end nodes.
- Execution guards: `maxSteps`, wall-clock timeout (a per-node guard plus an outer asyncio
  timeout), loop iteration limits, and a 4-round cap on tools inside one LLM node.
- A provider-neutral LLM layer: message/tool types, a scripted `MockLlm`, OpenAI and Anthropic
  adapters (pure translation functions, unit tested), and a factory that reads API keys from
  the environment only when that provider is requested.
- A tool registry with Pydantic argument validation and normalised errors, plus one
  deterministic demo tool backed by in-memory fixture data.
- An `ast`-based condition evaluator that rejects code execution attempts at compile time.
- Two endpoints: `POST /api/v1/workflows/validate` and `POST /api/v1/workflows/execute`.
- 141 tests total after this phase (API 89, shared Python 24, shared TypeScript 23, worker 3,
  web 2).
- A real contract bug fixed: tool names with dots were rejected because `llm.tools` used the
  node-id pattern. The shared fixtures made it fail loudly on both sides.

### Why this design

**Compile from the validated model, not from raw JSON.** The compiler receives `WorkflowGraph`,
so it never re-implements parsing and cannot be fed an unvalidated document.

**Refuse what cannot be executed faithfully.** Silently skipping an unsupported node would
produce a workflow that appears to run but does something different from the drawing. A compile
error that names the future phase is honest and actionable.

**Two tool entry points on purpose.** An `llm` node with `tools` runs a bounded ReAct loop
inside the node. A `tool` node runs one tool deterministically at a fixed graph position. That
covers agentic tool use and explicit steps without pretending one mechanism fits both.

**No `eval` for conditions.** Workflow JSON is user input. The evaluator parses with `ast` and
allows only literals, `input.x`/`output.y` paths, comparisons, boolean operators and
membership. Anything else is a compile error, so a malicious workflow cannot execute code.

**Limits are layered.** A guard before every node enforces steps, time and loop visits; an
outer `asyncio.wait_for` is the hard stop if a provider hangs inside a single call. Loop limits
are counted per loop target, which is easy to reason about and easy to test.

**Run records contain outcomes, not reasoning.** Steps carry a short summary, timing and an
error code. Prompts, tool arguments and tool results never reach the client. A test asserts
that a secret system prompt and an order id do not appear in the serialized run.

**Usage is `null` when unknown.** The mock never reports tokens. Aggregation returns `null` if
any call in the run lacked usage, instead of inventing a number.

**The mock is the default provider.** CI and demos need no keys. Real adapters are translation
tested; calling them is opt-in per request and requires the matching env var.

### Main trade-offs

| Decision | Cost | Benefit |
| --- | --- | --- |
| Reject unsupported node types | Some contract features are unusable until later phases | No silent no-op nodes |
| Condition branches limited to `true`/`false` | Less expressive than arbitrary labels | Unambiguous routing and validation |
| Tools allowed only inside `llm` or `tool` nodes | Two concepts | Explicit, predictable tool execution |
| Run state holds non-serializable objects (context, adapter) | Blocks checkpointing as-is | Simple per-run bookkeeping and partial results on failure |
| Synchronous execute endpoint | No streaming, no long runs | Small surface for P1; queue arrives in P2 |
| No prompts/arguments in run output | Less debuggable for the author | No reasoning or secret leakage to the browser |
| OpenAI/Anthropic translation tested only | Live behaviour unverified | Honest scope; no paid calls in CI |

### Five likely interview questions

**1. How does a workflow document become a running LangGraph?**
`validate_workflow_graph` returns a `WorkflowGraph`; `compile_workflow` checks node types, tool
names, condition branches and dead ends, then builds a `StateGraph` with one node function per
graph node. Static edges use `add_edge`; condition nodes use `add_conditional_edges` with a
mapping from `true`/`false` to target nodes. End nodes connect to `END`, and loop edges are
allowed because LangGraph supports cycles. `compile()` produces the runnable app.

**2. How do you enforce step, time and loop limits?**
Before each node, a guard checks total visits against `maxSteps`, elapsed wall clock against
`timeoutMs`, and visits to any loop target against `maxIterations + 1`. `run_compiled` also
wraps the invocation in `asyncio.wait_for` so a hanging provider cannot exceed the budget.
Errors come back as `STEP_LIMIT_EXCEEDED`, `TIMEOUT` or `LOOP_LIMIT_EXCEEDED`, and partial
steps collected so far are still returned because they live in a per-run context object.

**3. Why not use `eval` for condition expressions?**
Because workflows are user-supplied JSON; `eval` would be remote code execution. The evaluator
parses with `ast` and whitelists node types: literals, names, attribute paths, comparisons,
`and`/`or`/`not`, `in`/`not in`. Calls, subscripts, comprehensions, lambdas and private
attributes are rejected at compile time. Tests include `__import__('os').system(...)`,
`input.__class__` and `open('/etc/passwd')`.

**4. How do you stop prompts, tool arguments and secrets from leaking?**
Node steps store only a short status, timing and an error code; tool call records store the
tool name, status and duration. Arguments and results stay inside the graph state, which is
never serialized to the client. Provider errors surface only the HTTP status, never the response
body. API keys are read from the environment inside the factory and never stored in settings or
returned. A test asserts that a secret system prompt and an order id do not appear in the
serialized run.

**5. How do you test LLM-driven behaviour without paid keys?**
`MockLlm` replays a scripted list of responses, so tests can force a tool call, then a final
answer, and assert exactly what the second model call received. Provider adapters are tested at
the translation layer (message shapes, tool-call parsing, malformed payloads) with no network.
The honest limitation is stated everywhere: no live OpenAI or Anthropic call has been made, so
provider-specific runtime behaviour and cost are unverified.

### Evidence to show

- `apps/api/app/compiler/compiler.py` - graph assembly and compile-time checks.
- `apps/api/app/compiler/nodes.py` - node execution, guards, ReAct loop.
- `apps/api/app/compiler/expressions.py` - whitelist evaluator.
- `apps/api/app/llm/` - mock and provider adapters.
- `apps/api/tests/test_compiler.py` - routing, tool loop, limits, no-leak assertions.
- `apps/api/tests/test_api_workflows.py` - HTTP behaviour including 422s.
- `docs/STATUS.md` P1 rows 14-26 - the commands and their results.

## P2 - queue, streaming and chat

### What was built
- The compiler, LLM adapters, tools and a new run queue/job executor moved into
  `packages/engine` (`agentforge-engine`), shared by the API and the worker.
- A Redis reliable queue (queue list plus processing list) with startup recovery.
- Typed run events stored in per-run Redis Streams and delivered over SSE with replay and
  `Last-Event-ID` resume.
- `POST /api/v1/runs`, `GET /api/v1/runs/{id}`, `POST /api/v1/runs/{id}/cancel`,
  `GET /api/v1/runs/{id}/events`.
- A `/chat` page with a pure, unit-tested event reducer and an `EventSource` client.

### Why this design
- **Queue in Redis, not in the API process.** Execution can take seconds and a web request should
  not own it. The API validates, compiles and enqueues; the worker executes. This is the same
  split used by job platforms and keeps request latency bounded.
- **Processing list instead of a bare `BLPOP`.** A plain pop loses a job if the worker crashes
  mid-run. Moving it to a processing list and acknowledging on completion means a restart can
  recover it. This is the simplest reliable-queue pattern; a full implementation uses per-worker
  lists or a visibility timeout.
- **Redis Streams for events, not pub/sub.** Pub/sub drops messages when no one is listening.
  A stream lets a client connect late, replay the run, and resume from the last id it saw.
- **One event contract in the engine.** Events are produced next to the node that caused them,
  with a run-level sequence number added by the job executor. The browser reducer can therefore
  be pure and testable, and duplicate/out-of-order events are ignored by sequence.
- **Progress, not chain-of-thought.** Events carry node ids, durations and terse summaries.
  Prompts, tool arguments and tool results never enter the stream.

### Trade-offs
- Run metadata and events live only in Redis with a 24h TTL. That is cheap and fast, but not a
  durable audit log. Postgres run history is P7.
- One worker is supported. Requeue-on-start is correct for one worker; several workers would
  steal each other's processing entries.
- Token streaming is real only for the mock adapter. The provider adapters return whole messages
  and emit one `token` event; claiming token streaming for them would be false.
- SSE is one-way and simple. WebSocket status updates are deferred until there is a tested need.
- Compilation happens twice (API for fast feedback, worker before execution). It is deterministic
  and cheap, and it keeps the worker safe if a job was written by an older client.

### Likely interview questions
1. **Why a queue instead of running the workflow inside the request?**
   A run can take seconds and may call slow tools. A queue bounds request latency, survives API
   restarts, and lets the worker enforce timeouts independently. The API only validates and
   enqueues.
2. **How do you avoid losing a job when the worker crashes?**
   The job is moved to a processing list before execution and removed only after the run ends.
   On startup the worker requeues whatever remains in processing, giving at-least-once delivery.
3. **Why SSE rather than WebSockets?**
   The stream is server-to-client only. SSE is plain HTTP, reconnects automatically, and the
   browser resends `Last-Event-ID`, which maps directly onto Redis Stream ids for replay.
4. **How does the client handle duplicate or out-of-order events?**
   Every event carries a monotonic `seq`; the reducer ignores anything not greater than the last
   seen value. Replays after reconnection therefore cannot duplicate text.
5. **What stops secrets from leaking into the UI?**
   Events never include prompts or tool arguments, and error messages pass through `redact_text`,
   which masks API-key shapes, bearer tokens, `password=` values and credentials in URLs.

## P3 - visual builder

### What was built
- A React Flow canvas at `/builder` for all eight contract node types, with a palette, node
  configuration panel, workflow settings, undo/redo, localStorage save/load and JSON
  import/export.
- Connect-time edge rules and explicit loop edges with an iteration limit.
- A test-run panel that posts the graph to the API and renders streamed events.

### Why this design
- **The editor graph is looser than the contract.** Node config is stored as an unvalidated
  record, so a half-typed prompt or a draft with an unconnected node does not corrupt the store.
  `validateWorkflowGraph` runs when the user asks, and before a run. This mirrors how real editors
  separate "editing" from "validating" and avoids fighting the user on every keystroke.
- **Zustand with a small history stack.** The whole graph is one value; undo/redo is push/pop.
  This is simpler to reason about and test than per-node history, and the tests call store actions
  directly without rendering React.
- **Connect-time validation for actionable errors.** The shared validator cannot tell the user
  which drag caused a problem. `connectGraph` rejects self loops, End sources, Start targets,
  duplicate branches and unintended cycles immediately, while the schema remains the final gate.
- **Loops are opt-in.** A cycle is only stored when loop edges are enabled and `maxIterations`
  exists, matching the compiler's rule that every supported loop has a bound.
- **No autosave yet.** Autosave is easy to add but hard to make correct (debounce, conflict with
  explicit save, stale drafts). It is deliberately deferred rather than half-implemented.

### Trade-offs
- Local storage is per browser and has no versioning; server drafts arrive with P6.
- Dragging commits one history entry per drag, but typing in a field commits per keystroke, so
  undo can be fine-grained. Grouping edits would need a debounce layer.
- React Flow is only mounted client-side to avoid SSR issues with its DOM measurement.

### Likely interview questions
1. **Why keep an editor graph separate from the validated contract?**
   Users need to create incomplete states. Validating on every keystroke would block typing; a
   separate editor type with validation at explicit checkpoints keeps both usable and safe.
2. **How are cycles handled?**
   On connect, the store checks whether the target can already reach the source. If so, the edge
   is rejected unless loop edges are enabled and `maxIterations` is set; the stored edge is marked
   `isLoop`. The compiler independently enforces the same rule.
3. **How is undo/redo implemented and tested?**
   The store keeps `past` and `future` arrays capped at 50. Every mutating action pushes the
   previous graph and clears redo. Tests exercise add, undo, redo and redo-invalidation directly.
4. **Why React Flow?**
   It provides accessible node interaction, handles, minimap and zoom out of the box. Custom node
   components keep the visual language ours while the graph model stays plain JSON.
5. **What is not done in the builder?**
   Autosave, server-side drafts, keyboard shortcuts, copy/paste and a templates gallery. They are
   listed as gaps rather than presented as features.

## P4 - tool registry and safe tools

### What was built
- A registry that exposes each tool's name, description, JSON schema and safety note, plus a
  catalogue endpoint and a test endpoint that uses the worker's validation path.
- SSRF-protected `http.request`, read-only `sql.query_readonly` over a local demo dataset, a mock
  `web.search`, and the existing `demo.order_status`.
- A `/tools` page with schemas, safety notes and a JSON test form.

### Why this design
- **Validation in one place.** Tools declare a Pydantic model; the registry validates before the
  handler runs. The UI, the test endpoint and the worker all go through it, so there is no weaker
  path to execute a tool.
- **SSRF checks before sockets.** The URL is parsed, credentials and schemes rejected, hostnames
  checked, then every resolved address must be globally routable. Redirects are not followed
  because a redirect target would bypass the pre-flight check.
- **Defence in depth for SQL.** A statement allowlist is not enough on its own, so the connection
  is read-only and SQLite runs with `query_only`. Row and time limits bound cost.
- **Honest adapters.** `web.search` returns `live: false` instead of pretending to search.
- **Errors carry codes, not payloads.** Tool failures return a code and a message; submitted
  values are never echoed, which is why the auth-header test checks the secret is absent.

### Trade-offs
- The HTTP allowlist is opt-in. Without it, DNS rebinding remains possible between the pre-flight
  check and the request; this is documented rather than papered over.
- SQLite is used for the demo because it is easy to run read-only locally. A production connector
  would need a read-only role, a statement timeout and a query allowlist.
- The test endpoint executes tools synchronously in the API process. Tools are bounded and safe,
  but heavy tools belong in the worker or sandbox.

### Likely interview questions
1. **What is SSRF and how does this code stop it?**
   SSRF tricks a server into requesting internal resources. The tool rejects non-HTTP schemes,
   URL credentials, metadata hostnames, and any address that is not globally routable, including
   IPv4-mapped IPv6. It also refuses redirects and caps the response.
2. **Why resolve DNS and check IPs instead of blocking hostname strings?**
   Hostnames are attacker-controlled and can resolve anywhere. Checking every resolved address
   catches names like `localtest.me` that point at 127.0.0.1.
3. **How is SQL injection prevented?**
   The tool does not accept parameters from the model into a privileged connection. It only runs
   a single SELECT/WITH on a read-only SQLite file with `query_only`, rejecting comments and
   write keywords. For a real database, bound parameters and a read-only role are required.
4. **Why is the tool test endpoint not a security hole?**
   It runs the same validation and protections as the worker, returns typed rejections, and
   never echoes secrets. It does not bypass authentication because the API has no auth yet; that
   arrives with P6 and is listed as a gap.
5. **How do you test a network tool without network access?**
   Inject a resolver and an httpx `MockTransport`. Rejection tests never open a socket, and
   success, truncation, timeout and redirect behaviour are tested against deterministic doubles.

## P5 - sessions and document retrieval

### What was built
- Postgres sessions with a JSONB transcript, API endpoints, a sessions page, and session-aware
  chat. The worker appends successful turns and the engine seeds them before the current input.
- Documents and chunks with pgvector, chunking, deterministic embeddings, ingestion, listing,
  deletion and cosine similarity search.
- A `docs.search` tool usable from workflows.

### Why this design
- **Transcript in JSONB, not message rows.** A session is small and read as a whole. One row keeps
  reads cheap and the cap trivial; message-level querying is not a requirement yet.
- **The worker writes the transcript.** The API enqueues and returns immediately; only the worker
  knows whether the run succeeded. Recording on success avoids storing failed attempts.
- **History is passed explicitly in the job payload.** The worker does not read the database to
  build context, so a job is self-contained and replayable from its payload.
- **pgvector with a local embedding.** Retrieval is real (Postgres cosine search) even without a
  provider key. The embedding is clearly labelled lexical, not semantic.
- **One chunking/embedding implementation in the engine.** The API and worker cannot drift.

### Trade-offs
- Lexical hashing embeddings miss paraphrases. Provider embeddings would improve quality but add
  a key, cost and a dimension migration.
- No hybrid search or reranking; top-k cosine only.
- JSONB transcripts are not indexed for cross-session search.
- Transcripts are capped at 50 messages with no summarisation, so very old context is dropped.

### Likely interview questions
1. **How is session context passed to a run?**
   The API loads the session, takes the last 20 messages, and puts them in the job payload. The
   engine converts them to `ChatMessage`s and seeds the graph state before the current input.
2. **Why store the transcript in JSONB?**
   It is read and written as a unit, and the cap keeps it small. Separate rows would help
   cross-session analytics, which is not a current requirement.
3. **How does retrieval work end to end?**
   Ingestion normalises text, chunks it with overlap, embeds each chunk, and stores vectors. Search
   embeds the query and orders chunks by cosine distance using the HNSW index.
4. **Are the embeddings production quality?**
   No. They are deterministic lexical hashes for offline tests and demos. The interface allows a
   provider embedding to replace them; that is documented as a limitation.
5. **What happens if the worker crashes after a successful run but before writing the transcript?**
   The job stays in the processing list and is retried, so the transcript write is at-least-once.
   The update is idempotent per run in practice because the run id is recorded with each message,
   though duplicate turns are possible and not yet deduplicated.

## P6 - versions, publishing and API keys

### What was built
- Workflow drafts with CRUD, immutable published versions, version comparison, rollback and
  version-pinned runs.
- API keys hashed at rest, admin-token-protected management, a rate-limited public run endpoint,
  and pages to drive all of it.

### Why this design
- **Publish is the only way to create a version.** The draft can change freely, but a run either
  pins a version id or resolves the published pointer at submission time, so a run is reproducible.
- **Rollback moves a pointer.** It does not copy or rewrite graphs, which keeps history honest and
  makes "which version ran?" a single column.
- **Deduplicated publishing.** Publishing an unchanged draft reuses the latest version instead of
  adding identical rows.
- **Explicit job provenance.** The queue payload and run hash carry `workflowId` and `versionId`;
  the worker needs no database lookup to know what it is running.
- **Keys as hashes, shown once.** A database leak does not expose usable keys, and the prefix is
  enough for a human to identify one.
- **Operator token instead of fake auth.** Without user accounts, key management is gated by
  `ADMIN_TOKEN` and returns 503 when unset rather than silently allowing anyone.

### Trade-offs
- No workspaces, so all workflows, sessions and documents share one namespace.
- Public runs are mock-only; exposing paid providers publicly would need quotas, billing and abuse
  controls.
- Fixed-window rate limiting can allow a burst across a minute boundary.
- Structural diff is enough to review graph changes, but prompt text changes appear only as
  "config changed" for that node.
- The published pointer is a single column; staged rollouts or percentage traffic splits are out
  of scope.

### Likely interview questions
1. **How do you guarantee a run is reproducible?**
   Publishing writes a frozen graph row. Runs record the workflow and version ids, and a pinned run
   loads that row rather than the mutable draft.
2. **What is the difference between rollback and a new version?**
   Rollback repoints the published version to an existing snapshot. A new publish creates a new
   immutable row from the current draft.
3. **How are API keys protected?**
   Only a SHA-256 hash and a prefix are stored. The full key is returned once. Lookup hashes the
   presented key and compares hashes; revocation is a timestamp checked on every request.
4. **Why is key management behind ADMIN_TOKEN?**
   There is no user authentication yet. An operator token prevents anyone on the network from
   minting keys, and the endpoint refuses to operate when the token is unset.
5. **How is abuse limited on the public endpoint?**
   Each key gets 30 requests per fixed 60-second window, counted atomically in Redis, with a
   `Retry-After` header on 429. IP-based limits and sliding windows are not implemented.

## P7 - durable run history and trace timeline

### What was built
- A worker hook that persists every finished run to Postgres: run summary, node steps, tool calls
  and the full event list.
- Read endpoints for run lists and traces, a status endpoint that survives Redis expiry, and SSE
  replay from Postgres.
- A `/runs` page with a node timeline, tool calls and expandable events.

### Why this design
- **Parse from events, not from a second code path.** Steps and tool calls are reconstructed from
  what was emitted, so the persisted trace cannot disagree with what the client saw.
- **Redis for live, Postgres for durable.** The stream stays the fast path; Postgres is the
  archive. Each store has one job and the fallback is explicit.
- **Idempotent by run id.** A crashed worker may re-execute a job; replacing the run's rows keeps
  history correct instead of duplicating steps.
- **Honest unknowns.** Mock runs report no usage, so the API returns `usageAvailable: false` and
  `costStatus: "unavailable"` rather than zeros that look measured.
- **Tests do not destroy local data.** Cleanup snapshots ids and deletes only rows the test
  created, so the suite is safe to run against a development database.

### Trade-offs
- Every finished run costs one read of the event stream plus several inserts; batching is not
  implemented.
- `run_events` grows without a retention policy, and there is no pagination beyond a limit.
- Token and cost stay unavailable for real providers until the adapters return usage, and no
  pricing table exists.
- SSE replay is a one-shot dump of persisted events; it does not simulate timing.
- No benchmark, so no latency percentiles are claimed.

### Likely interview questions
1. **Why keep both Redis streams and Postgres events?**
   Redis gives low-latency live streaming with a TTL; Postgres keeps an auditable history after
   the TTL. The read path falls back deliberately instead of pretending the cache is durable.
2. **How do you avoid double-counting steps when a job is retried?**
   History is keyed by `run_id`; a re-record deletes that run's steps, tool calls and events in
   the same transaction and inserts the fresh parse.
3. **Where do durations and token counts come from?**
   Durations are differences between event timestamps. Tokens come only from provider usage
   metadata; when it is absent the API says unavailable instead of estimating.
4. **What does the trace let you debug?**
   Which nodes ran, in what order, how long each took, which tools were called, and the exact
   events — enough to locate a slow node or a failed tool without re-running.
5. **What would you change before production?**
   Add retention and partitioning for events, pagination and filters, provider usage reporting,
   a pricing table with dated prices, and sampling or batching for high run volumes.

## P8 - sandboxed code execution and approval-gated integrations

### What was built
- A separate `apps/sandbox` FastAPI service. It refuses to execute unless enabled and given the
  shared token, and it runs each snippet in a subprocess with memory, CPU, file-size, file
  descriptor, output and wall-clock limits.
- `code.execute`, `slack.post_message` and `github.create_comment` tools. The first forwards to
  the sandbox; the other two read server-side credentials.
- A `consequential` flag on tools and an approval gate in the registry. Runs must name approved
  tools in `approvals`; the API validates and forwards them; the UI exposes the choice.
- Live verification through Compose: `stdout: "42\n"` from the sandbox, `APPROVAL_REQUIRED`
  without approval, `timedOut: true` / `exitCode: -9` for an infinite loop.

### Why this design was chosen
- **Process isolation inside a container.** The API process never imports or executes user code.
  Two layers (container and subprocess) mean a bug in one does not immediately expose the API.
- **Deny by default.** The sandbox is off without `SANDBOX_ENABLED=true`, rejects missing or
  wrong tokens, and the code tool refuses to run without configuration. A misconfigured
  deployment fails closed.
- **Approval is data, not a UI convention.** The registry enforces it, so the worker, the tool
  test endpoint and any future caller obey the same rule. A UI-only checkbox would be bypassable
  with curl.
- **Credentials stay server-side.** The GitHub API base is configuration, not a tool argument,
  so a prompt cannot redirect the token to another host. The Slack webhook is read from env and
  never returned.

### Trade-offs
- Resource limits are per subprocess, not a full VM or gVisor boundary. The sandbox shares the
  Docker network, so outbound sockets are not blocked by the executor.
- The sandbox service is synchronous per request with a short timeout (max 10 s). Long jobs
  would need a queue and a result store.
- Approvals are a flat list of tool names, not per-argument review. A reviewer cannot approve
  "comment on repo X" while rejecting repo Y.
- No live Slack/GitHub verification was possible without credentials; boundary tests prove the
  request shape, not the provider's response.

### Likely interview questions
1. **Why not run the code in a thread or a `subprocess` inside the API?**
   A subprocess still shares the API's filesystem, environment and network namespace, and a bug
   in limits could take the API down. A separate container with a read-only root, no
   capabilities and an unprivileged user gives a real boundary; the API only makes an HTTP call.
2. **How do you stop an infinite loop?**
   Three layers: the request's `timeout_seconds` is capped at 10 s, the executor kills the whole
   process group on timeout, and `RLIMIT_CPU` is a second ceiling if wall-clock handling fails.
   The result reports `timedOut: true` rather than pretending it succeeded.
3. **Where is the approval enforced, and why there?**
   In the tool registry, keyed on the tool name, because every caller goes through
   `registry.execute`. The API and UI only collect the approval; they do not decide whether it
   is required. Public API-key runs send no approvals, so consequential tools fail closed.
4. **What stops the GitHub token from leaking or being redirected?**
   The token is read from the environment, used in an `Authorization` header, and never logged or
   returned. The API base is fixed by configuration, and the repository is validated against a
   strict `owner/name` pattern, so tool input cannot change the destination host.
5. **What is still unsafe about this sandbox?**
   It shares the Docker network, so code can open outbound connections; a production deployment
   needs egress filtering or a network-isolated sandbox, plus seccomp/AppArmor and a
   rootless runtime. Memory limits are `RLIMIT_AS`, which some native libraries ignore.

## P9 - evaluations

### What was built
- Evaluation datasets (max 25 cases) attached to a workflow. A case is `name`, `input` and an
  `expected` object.
- An inline evaluation runner that executes each case against the published version, records the
  checks, output, error and duration, and pins the version number in the summary.
- Deterministic checks in the engine: run status, `contains`, `notContains`, required tools,
  maximum duration and maximum steps. An optional LLM judge is a callable.
- A compare endpoint and `/evaluations` page showing per-check explanations and a per-case diff.
- Live run: score 0.5 with `missing: refunded`, and a comparison with delta 0.0 across two runs.

### Why this design was chosen
- **Explainable scores over a single number.** Every check stores its own detail, so a failing
  case says what failed instead of only lowering a percentage.
- **Checks live in the engine.** The API, a future worker, or a CLI would score identically; the
  HTTP layer only loads data and persists results.
- **Skipped is not passed.** A judge without a provider is stored as `skipped` and excluded from
  the score. Counting it as a pass would inflate results in CI.
- **Version pinning.** A run records `versionId` and `versionNumber`, so a comparison between
  versions is meaningful and a draft edit cannot silently change an old result.
- **Inline execution.** Datasets are small and deterministic; queueing would add latency and
  complexity without improving correctness at this size.

### Trade-offs
- Inline execution blocks the request; 25 cases and 30 s per case are hard limits.
- A judge is only as good as the provider and is not calibrated against human labels.
- `contains` checks are substring matches, so they cannot detect a correct answer phrased
  differently. Semantic scoring needs the judge.
- Results are stored but there is no retention policy or pagination.
- Datasets cannot be edited or deleted through the API yet; they cascade when the workflow is
  deleted.

### Likely interview questions
1. **How do you compare two agent versions fairly?**
   Run the same dataset against both, with the same provider and checks, and compare per-case
   statuses. The run stores the version number so the comparison cannot drift.
2. **Why not use an LLM judge for everything?**
   Judges cost money, vary between calls and are hard to audit. Deterministic checks catch the
   regressions that matter most here (status, required tool, key text) for free and are stable
   in CI. The judge is additive for qualities that cannot be expressed as a rule.
3. **What stops a skipped check from looking like a pass?**
   `skipped` is a separate field, excluded from the score, and the summary reports
   `judge: unavailable`. The UI renders "skipped" in amber, not green.
4. **How is a score computed?**
   Each case scores `passed_checks / considered_checks`; the run score is the share of cases that
   passed. Errored cases count as failures in the run score and carry an error code.
5. **What would you add before trusting these numbers in production?**
   Judge calibration against human labels, repeated runs to measure variance, cost tracking per
   evaluation, and queued execution with progress events for larger datasets.

## P10 - templates and release

### What was built
- Five use-case templates that are validated graphs, not mockups. A/B/D run on fixture data; C
  needs ingested documents; E needs a GitHub token and an approval.
- A `demo.appointment_slots` fixture tool so the clinic template demonstrates tool validation and
  an explicit "nothing was booked" limitation.
- A template catalogue endpoint and a one-click import that creates a draft. Publishing stays a
  separate action.
- A Playwright E2E test for the import flow, with API cleanup, and a CI job for it.
- README deployment notes for Vercel and Railway, explicitly marked as not deployed.

### Why this design was chosen
- **Templates are data, not code.** The catalogue lives in the engine package, so the API, tests
  and future CLI read the same graphs. A template cannot drift from what the compiler accepts
  because every template is validated in tests.
- **Honest status labels.** A template that needs a token or documents says so. Claiming all five
  are "live" would fail the first time a reviewer clicked one.
- **Draft-only import.** Importing cannot publish or run, so a template cannot silently change
  what the public endpoint serves.
- **E2E on the real flow.** The test drives the browser through import and the workflows page and
  then deletes the draft through the API, so repeated runs do not pile up data.

### Trade-offs
- Templates are Python literals rather than JSON files a non-developer could edit. A JSON
  catalogue with a schema would be friendlier; it needs a loading path in the API image.
- The clinic template stops at confirmation. Real booking needs a calendar tool and an approval
  flow for the write action.
- The code review template posts a comment, not a full review with inline suggestions.
- The E2E suite is one test. It proves the import path, not the whole product.
- The CI e2e job builds the whole compose stack on every run, which is slow.

### Likely interview questions
1. **How do you keep templates from rotting?**
   Every template is validated by the shared validator in an API test, and two of them are also
   executed through the engine, so a schema or compiler change breaks the test suite first.
2. **Why separate import from publish?**
   A draft is editable and private; publishing creates an immutable version. Coupling them would
   let a template import change what callers get.
3. **How do you avoid overstating integrations?**
   Each template carries `status`, `requirements` and `approvals`, and the UI renders them. C and
   E are visibly marked as needing configuration.
4. **What does the E2E test actually prove?**
   That the templates page loads real data from the API, that import creates a draft, and that
   the workflows page lists it. It does not prove publishing or running, which are covered by API
   tests and a manual run.
5. **What is the biggest gap before this is production-ready?**
   Authentication and workspace isolation. Today any caller can read and mutate workflows, so the
   API must stay private until auth exists.

## P11 - making the shop order assistant actually run

### What was built
- `apps/order-service`, a small FastAPI service the agent calls over HTTP: bearer auth,
  SQLite storage, `GET /orders/{id}`, `POST /handoffs`, `GET /handoffs`, `/healthz`. It refuses
  every request with 503 when `ORDER_API_TOKEN` is unset, and it runs as a non-root user in its
  own container with a persistent volume for tickets.
- Two tools: `orders.lookup` (pulls an order id out of free text, calls the service, turns a 404
  into `found: false`, turns a 401 into `ORDER_API_UNAUTHORIZED`) and `support.create_handoff`
  (writes a ticket and returns its id).
- The shop template now branches on the tool result: known order -> LLM summary; unknown order ->
  create ticket -> LLM reply that cites the ticket id.
- Tool output is passed to the next LLM node as a system message, so the answer is grounded in
  the tool result rather than the prompt alone.
- `/chat?workflow=<id>` runs a published workflow, and `/workflows` links to it with "Open chat".
- Compose, CI, README, STATUS and the tests were updated with the new service.

### Why this design was chosen
- **A real HTTP hop instead of a fixture.** The previous version of this template called a Python
  function with hard-coded orders. That proved tool calling, but not the part that matters in
  production: auth headers, non-2xx responses, timeouts and a second process. Moving the data
  behind HTTP forced the tool to handle 401/404/500 honestly.
- **A separate service, not endpoints inside the API.** The order service has its own token and
  its own database. The agent's credential is scoped to that service, and a bug in the tool
  cannot corrupt the platform's own tables.
- **Fail closed on missing config.** An empty token returns 503 rather than "auth disabled", so a
  misconfigured deployment cannot expose order data. There is a test for it.
- **Two tools, not one.** Lookup is read-only; creating a ticket writes. Keeping them separate
  means the graph can decide when a write happens, and the approval mechanism could later gate
  just the write without touching the read path.
- **Branch on data, not on the model's opinion.** The condition is
  `output.result.found == True`, a deterministic expression over the tool result. The model
  writes the sentence; it does not decide whether a person gets involved.

### Trade-offs
- The order service is a demo. Orders are seeded, tickets live in SQLite, and there is no
  helpdesk behind `support.create_handoff`. The graph, the auth and the error handling are real;
  the business data is not.
- Chat answers still come from the deterministic mock LLM unless a provider key is configured, so
  the wording is fixed. The tool calls, timing and ticket are real.
- Handoff is not approval-gated because it only writes to the demo service. A real helpdesk
  integration should require approval, like `github.create_comment` does.
- Adding a service grows the compose stack: one more image, port and healthcheck. For a portfolio
  demo that is acceptable; for a single-container deployment it is not.
- The E2E test asserts on tool names in the timeline, not on answer wording, because wording
  depends on the provider.

### Likely interview questions
1. **How does the assistant decide to escalate to a human?**
   The tool returns `found: false` for a 404 or an unparseable question, the condition node
   evaluates `output.result.found == True`, and the false branch creates a ticket before the
   reply. The decision is deterministic and testable; the model only phrases the message.
2. **What happens when the order service is down or misconfigured?**
   Connection errors and 5xx responses raise a typed `ToolError` (`ORDER_API_UNAVAILABLE`,
   `ORDER_API_ERROR`), the run fails with that code, and the UI shows a failure rather than a
   fabricated status. A missing token on the service side returns 503; a rejected token returns
   `ORDER_API_UNAUTHORIZED`.
3. **Why is the tool result injected as a system message instead of being appended to the user
   turn?**
   It keeps the user's message unchanged for transcript purposes and marks the data as
   authoritative context. It is also what the OpenAI/Anthropic tool-calling formats expect: tool
   output is separate from user text.
4. **How would you point this at a real shop?**
   Replace `ORDER_API_URL` and `ORDER_API_TOKEN`, and adjust the field mapping in
   `orders.lookup` to the real response shape. The graph, validation and error handling stay the
   same; that is the point of keeping the tool contract narrow (`question` in, a small result
   out).
5. **What did you verify, and what is still unverified?**
   Verified: 155 engine tests, 7 order-service tests, 82 API tests, 2 Playwright E2E tests, and a
   live compose run where order 1001 returns a status and order 9999 creates ticket
   `HND-92C400` that is visible in `GET /handoffs`. Unverified: a real shop API, a real helpdesk,
   and real model wording (no provider key was used).
