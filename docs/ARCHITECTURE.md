# Architecture notes (P0)

This document explains the pieces that exist today and the reasoning behind them. Anything
not described here is not implemented yet.

## Component map

| Component | Path | Responsibility today |
| --- | --- | --- |
| Web | `apps/web` | Status page, shared-schema validation demo, Vitest tests |
| API | `apps/api` | App factory, health endpoints, workflow routes, LangGraph compiler, LLM adapters, tool registry, DB models, Alembic |
| Worker | `apps/worker` | Redis connection, graceful shutdown, URL redaction helper |
| Shared contract | `packages/shared-schema` | Zod + Pydantic models, graph rules, fixtures |
| Database | `docker-compose.yml` | Postgres 16 with pgvector extension available |
| Order service | `apps/order-service` | Demo order API (bearer auth, SQLite) the shop template calls over HTTP |

## Contract and validation flow

```mermaid
sequenceDiagram
  participant U as User (browser)
  participant W as Next.js web
  participant S as @agentforge/shared-schema
  participant A as FastAPI (P1)
  participant P as agentforge-schema (Python)

  U->>W: edits / imports workflow JSON
  W->>S: validateWorkflowGraph(input)
  S-->>W: {ok, issues[]} with typed codes
  Note over A,P: From P1 the API re-validates every document
  A->>P: validate_workflow_graph(payload)
  P-->>A: {ok, graph, issues[]} (camelCase JSON)
```

Both validators run the same two stages:

1. **Shape parsing.** Zod (`workflowGraphSchema`) or Pydantic (`WorkflowGraph`) rejects unknown
   fields, wrong types, out-of-range values, and unknown node config keys.
2. **Graph rules.** A pure function walks the parsed graph and returns issue codes.

### Graph rules

| Code | Rule |
| --- | --- |
| `INVALID_DOCUMENT` | The document does not match the schema (shape, type, unknown key, bad enum). |
| `DUPLICATE_NODE_ID` | Node ids must be unique. |
| `MISSING_START` | Exactly one start node is required. |
| `MULTIPLE_START` | More than one start node. |
| `MISSING_END` | At least one end node is required. |
| `DUPLICATE_EDGE_ID` | Edge ids must be unique. |
| `EDGE_UNKNOWN_NODE` | An edge references a node id that does not exist. |
| `SELF_LOOP` | An edge connects a node to itself. |
| `START_HAS_INCOMING` | Start nodes cannot have incoming edges. |
| `END_HAS_OUTGOING` | End nodes cannot have outgoing edges. |
| `UNREACHABLE_NODE` | Every node must be reachable from the start node. |
| `UNEXPECTED_CYCLE` | A cycle exists whose back edge is not marked `isLoop`. |
| `LOOP_LIMIT_REQUIRED` | A loop edge exists but `settings.maxIterations` is missing. |
| `LOOP_EDGE_OUTSIDE_CYCLE` | An edge is marked `isLoop` but does not return to its source. |

Cycle detection is a DFS that records back edges and reconstructs the edge path of each cycle.
Reachability is a BFS from the start node over usable edges (edges with known endpoints and no
self-loop). Both are iterative/simple enough to read in one sitting, which matters more here
than asymptotic polish at 200 nodes maximum.

### Why a manifest instead of generated code

`packages/shared-schema/fixtures/manifest.json` lists every fixture with its expected outcome
and issue codes. The Zod suite and the Pytest suite both read it. Adding a rule means:

1. Add a fixture that violates it.
2. Add the expected code to the manifest.
3. Implement the rule on both sides until both suites pass.

That keeps the contract honest without a codegen pipeline. The cost is writing the rule twice;
the benefit is idiomatic code on each side and no generated files to review.

## Persistence

`workflows` (migration `0001_create_workflows`):

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `uuid` | Primary key, generated in Python |
| `name` | `varchar(200)` | Display name |
| `description` | `text` | Optional |
| `schema_version` | `varchar(16)` | Defaults to `'1'` in the database |
| `graph` | `jsonb` | The validated workflow document |
| `created_at` | `timestamptz` | `now()` default |
| `updated_at` | `timestamptz` | `now()` default, updated on ORM update |

Constraint `ck_workflows_graph_is_object` enforces `jsonb_typeof(graph) = 'object'`, so a
JSON array cannot be stored as a graph even if application code is wrong.

Deliberately absent until their phases: workflow versions (P6), runs (P2/P7), sessions (P5),
documents/embeddings (P5), workspaces and API keys (P6/P10).

## Request and test topology

- Local: `docker compose up --build` starts web:3000, api:8000, worker, postgres:5432,
  redis:6379. The API container runs migrations, then serves.
- CI: the Python job starts `pgvector/pgvector:pg16` and `redis:7-alpine` as service
  containers, applies migrations, then runs the suite. The web job runs lint, typecheck,
  Vitest and `next build`. No provider API keys are required.
- Tests use `APP_ENV=test`, which switches the engine to `NullPool` so each pytest-asyncio
  event loop gets its own connections. Database tests run inside an outer transaction that is
  rolled back, using `join_transaction_mode="create_savepoint"`.

## Compiler and execution (P1)

Pipeline: `validate_workflow_graph(document)` -> `WorkflowGraph` -> `compile_workflow(graph,
registry=...)` -> `CompiledWorkflow.run(input, adapter)` -> `RunResult`.

### Node mapping

| Contract node | Compiled behaviour |
| --- | --- |
| `start` | Seeds the conversation with the workflow input as a user message. |
| `llm` | Calls the adapter with the system prompt, history and configured tool specs. If the model requests tools, runs a bounded ReAct loop (max 4 rounds) and feeds results back. Output is `{"text": ...}`. |
| `tool` | Resolves `input.*` argument references, validates arguments, executes one tool. Output is `{"result": ...}`. |
| `condition` | Evaluates the compiled expression against `input` and `output`, stores the route, and lets a conditional edge pick the `true` or `false` target. |
| `end` | Selects `config.outputKey` from the previous output (or the whole object) as the run result. |
| `memory`, `human_approval`, `sub_agent` | Compile error `NODE_TYPE_NOT_SUPPORTED` naming P5/P8/P10. |

### Edge mapping

- Edges from a `condition` node require `sourceHandle` `"true"` or `"false"`, exactly one per
  branch; they become `add_conditional_edges` mappings.
- All other edges become static `add_edge` calls. End nodes connect to LangGraph `END`.
- A non-end node with no outgoing edge is a compile error (`DEAD_END_NODE`).
- Edges marked `isLoop` form real cycles; the target node's visits are counted at runtime.

### Limits

| Limit | Source | Enforcement |
| --- | --- | --- |
| `maxSteps` | `settings.maxSteps` | Guard before each node counts total visits. |
| Wall clock | `settings.timeoutMs` | Guard before each node and an outer `asyncio.wait_for`. |
| Loop iterations | `settings.maxIterations` | Visit count per loop target may not exceed `maxIterations + 1`. |
| Tool rounds | constant `MAX_TOOL_ROUNDS = 4` | Checked inside the LLM node's ReAct loop. |

### Error codes

Compile time: `NODE_TYPE_NOT_SUPPORTED`, `UNKNOWN_TOOL`, `MISSING_CONDITION_HANDLE`,
`DUPLICATE_CONDITION_HANDLE`, `INVALID_CONDITION_HANDLE`, `DEAD_END_NODE`,
`UNSAFE_EXPRESSION`, `INVALID_EXPRESSION`, `LOOP_LIMIT_REQUIRED`.

Runtime: `STEP_LIMIT_EXCEEDED`, `LOOP_LIMIT_EXCEEDED`, `LOOP_LIMIT_REQUIRED`, `TIMEOUT`,
`TOOL_ROUND_LIMIT`, `TOOL_INPUT_INVALID`, `TOOL_ERROR`, `UNKNOWN_TOOL`,
`TOOL_ARGUMENT_UNRESOLVED`, `MISSING_OUTPUT_KEY`, `EXPRESSION_EVALUATION_FAILED`,
`PROVIDER_NOT_CONFIGURED`, `LLM_BAD_TOOL_ARGUMENTS`, `LLM_HTTP_ERROR`, `NODE_FAILED`,
`INTERNAL_ERROR`.

### Condition expression grammar

Allowed: string/number/boolean/`None` literals, `input.<path>` and `output.<path>`,
comparisons (`==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `not in`), `and`, `or`, `not`.
Rejected at compile time: function calls, imports, subscripts, comprehensions, lambdas, private
attributes (`input.__class__`). A non-boolean result is a runtime error, not a silent truthy
value.

### LLM and tool seams

`app/llm/base.py` defines `ChatMessage`, `ToolCall`, `ToolSpec`, `LlmResponse`, `TokenUsage`
and the `LlmAdapter` protocol. `MockLlm` replays a script and never reports usage. The OpenAI
and Anthropic modules expose pure translation functions (`to_openai_messages`,
`parse_openai_response`, `to_anthropic_messages`, `parse_anthropic_response`) that are unit
tested; only `complete()` performs network I/O.

`app/tools/registry.py` validates arguments with a Pydantic model per tool, converts validation
failures into `TOOL_INPUT_INVALID` without echoing submitted values, and normalises handler
exceptions into `TOOL_ERROR` with the exception type only. `demo.order_status` uses in-memory
data. Real tools, SSRF protection and read-only SQL are P4/P8.

### Run result

`RunResult` carries status, provider, model, output, steps, tool calls, usage and an optional
error. A step is `{nodeId, nodeType, status, startedAt, durationMs, summary, errorCode}`; a tool
call record is `{toolName, status, durationMs}`. Prompts, arguments and results are never part
of this shape.

### Not implemented here

Queueing, SSE, persistence of runs, checkpoints, cancellation and reconnection are P2/P5/P7
work. The compiler keeps non-serializable objects in graph state, which is fine without a
checkpointer but must change before checkpointing lands.


## P2 - execution, queue and event streaming

### Package boundaries
- `packages/engine` owns everything needed to execute a graph: validation-to-LangGraph
  compilation, LLM adapters, tools, run queue access and the job executor.
- `apps/api` depends on the engine for validation/compile checks and enqueues runs. It does not
  execute workflows.
- `apps/worker` depends on the engine, polls the queue and executes jobs.

### Queue protocol
| Key | Type | Purpose |
| --- | --- | --- |
| `agentforge:runs:queue` | list | pending jobs (JSON payloads) |
| `agentforge:runs:processing` | list | jobs taken by a worker, not yet acknowledged |
| `agentforge:run:{id}` | hash | status, provider, model, output, usage, error, timestamps |
| `agentforge:run:{id}:events` | stream | typed events with ids used for SSE replay |
| `agentforge:run:{id}:cancel` | string | cancellation flag |

`BLMOVE queue -> processing` takes a job; `LREM` acknowledges it after the run ends. A worker
requeues the processing list at startup.

### Event contract
```json
{"runId":"...","seq":4,"at":"2026-12-18T18:05:44.042580+00:00",
 "type":"token","nodeId":"answer","delta":"mock"}
```
Types: `node_start`, `node_end` (status, durationMs, summary, optional errorCode), `token`
(delta), `tool_call`, `tool_result` (toolName, status, durationMs), `error` (code, message,
optional nodeId/issues), `done` (status, output, usage, error). Fields are camelCase; optional
fields are omitted rather than sent as null, except inside `done` where `output`/`usage`/`error`
are always present so clients can distinguish "empty" from "unknown".

### SSE behaviour
- Streams from the beginning by default, or after the id in `Last-Event-ID`.
- Ends after a `done` event, or when the run is already terminal and no more events exist.
- No heartbeat comments yet; a client that loses the connection reconnects and resumes.

## P11 - the order service and the shop template

The shop assistant is the only template that talks to another process. The shape matters more
than the demo data, so it is written down here.

```
start -> orders.lookup -> condition(output.result.found == True)
          true  -> llm(summarize)        -> end
          false -> support.create_handoff -> llm(reply with ticket id) -> end
```

- `orders.lookup` reads `ORDER_API_URL` and `ORDER_API_TOKEN` from the environment at call time.
  It extracts an order id from free text when `order_id` is not supplied, sends one GET with a
  5 s timeout and no redirects, and caps the response at 64 KiB. A 404 becomes
  `found: false`; 401/403 raise `ORDER_API_UNAUTHORIZED`; other 4xx/5xx raise
  `ORDER_API_ERROR`; transport failures raise `ORDER_API_UNAVAILABLE`.
- `support.create_handoff` posts a ticket and returns its id. It is not approval-gated because it
  writes only to the bundled service; a real helpdesk write should be gated like
  `github.create_comment`.
- Tool results reach the following LLM node as a system message, so the summary is grounded in
  the response rather than in the model's assumptions.
- The order service keeps its own token and SQLite file. It returns 503 for every endpoint when
  `ORDER_API_TOKEN` is empty, so an unconfigured deployment fails closed rather than exposing
  order data.
- The order service is a demo: seeded orders 1001-1003, no helpdesk behind `/handoffs`, and no
  product catalogue.
