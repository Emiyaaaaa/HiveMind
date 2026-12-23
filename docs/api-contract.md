# Frontend ↔ Backend API Contract (v1)

This document freezes the HTTP surface that the Next.js console relies on
(see [`frontend/lib/api.ts`](../frontend/lib/api.ts)). The Java/Spring Boot
server in [`backend-java/`](../backend-java/) implements these endpoints.

The Next.js dev server proxies `/api/*` → `${AGENTFLOW_API_URL}/*`
(see [`frontend/next.config.mjs`](../frontend/next.config.mjs)). All paths
below are relative to that backend root.

## Conventions

- Timestamps are ISO-8601 with timezone offset (`2026-05-13T06:00:00+00:00`).
- IDs are ULIDs encoded as 26-character strings.
- JSON keys use `snake_case`. The frontend types in
  [`frontend/lib/types.ts`](../frontend/lib/types.ts) are the source of truth.
- Errors return `{"detail": "<message>"}` with a non-2xx status code.
- **Auth (optional).** When `AGENTFLOW_AUTH_ENABLED=true`, every `/v1/*`
  endpoint except `GET /v1/health` requires
  `Authorization: Bearer <api-key>` or `X-Api-Key: <api-key>`. Each key maps
  to an organization (`tenant_id`) and role (`viewer` | `operator` | `admin`).
  Keys may additionally be constrained to one project or one Agent using
  `key:organization:role[:project_id[:agent_id]]`; a narrower scope is never
  allowed to access a sibling resource and returns 404. Missing key → 401;
  insufficient role within an allowed scope → 403.
  Auth is **off by default** for local development.

### Roles

| Role | Capabilities |
| --- | --- |
| `viewer` | List/get agents, runs, versions, SSE |
| `operator` | viewer + create/cancel/retry/resume runs |
| `admin` | operator + create/update/restore agents + data erasure / retention purge |

## Endpoints

### `GET /v1/health`

Health probe.

```json
{
  "status": "ok",
  "version": "0.1.0",
  "adapters": ["echo", "langgraph"]
}
```

`adapters` lists whatever is registered at runtime, so it also contains any
adapter plugin installed through the `agentflow.adapters` entry-point group.

### `POST /v1/agents` → 201

Request:

```json
{
  "name": "writer",
  "description": "optional",
  "adapter": "echo",
  "config": {},
  "project_id": "01HZ..."
}
```

Response: a full `Agent` record (see schema below). Returns 409 if `name`
already exists.

### `POST /v1/projects` → 201

Organization administrators create projects with `name` and optional
`description`. `GET /v1/projects` lists only projects visible to the current
organization/project scope; `GET /v1/projects/{id}` returns one visible project.

### `GET /v1/agents` → 200

Response: `Agent[]` ordered by `created_at` descending.

### `GET /v1/agents/{id}` → 200

Response: `Agent`. 404 if missing.

### `GET /v1/agents/{id}/quota` → 200

Current period usage against the agent's configured token/cost quota
(`Agent.config.quota`). When no quota is configured, `active` is `false` and
limits are null.

Response: `AgentQuotaStatus`. 404 if the agent is missing.

### `PATCH /v1/agents/{id}` → 200

Partial update. When `adapter`, `config`, or `description` change, `version`
increments and a row is appended to `agent_versions`. Name-only updates do
not bump the version. Optional `note` is stored on the new snapshot.

Request (all fields optional):

```json
{
  "name": "writer-v2",
  "description": "optional",
  "adapter": "langgraph",
  "config": { "model": "openai/gpt-4o-mini" },
  "note": "enable langgraph"
}
```

Response: updated `Agent`. 404 if missing; 409 if `name` collides.

### `GET /v1/agents/{id}/versions` → 200

Response: `AgentVersion[]` ordered by `version` descending.

### `GET /v1/agents/{id}/versions/{version}` → 200

Response: `AgentVersion`. 404 if agent or version missing.

### `GET /v1/agents/{id}/versions/diff?from=1&to=2` → 200

Response: `AgentVersionDiff` comparing two snapshots (adapter / description /
config added·removed·changed).

### `POST /v1/agents/{id}/versions/{version}/restore` → 200

Copy the snapshot's adapter/config/description onto the live agent as a **new**
version (does not delete history). No-op (no bump) when already identical.

### `POST /v1/threads` → 201

Request:

```json
{
  "agent_id": "01HZ...",
  "title": "Support chat",
  "user_id": "user-42",
  "project_id": null
}
```

Creates a conversation thread scoped to the agent (and tenant). `title` and
`user_id` are optional. `project_id` defaults to the agent's project when
omitted. Returns 404 if the agent is not visible to the caller.

### `GET /v1/threads?limit=50` → 200

Response: `Thread[]` for the caller's tenant/project/agent scope, newest first.

### `GET /v1/threads/{id}` → 200

Response: one `Thread`. 404 if missing or not visible (including cross-tenant).

### `GET /v1/threads/{id}/messages?cursor=&limit=50` → 200

Merged transcript across all Runs in the thread, ordered by run time then
message index. Each item includes `run_id` plus the usual Message fields.
The first response is the newest page; `next_cursor` is an opaque
`run.created_at|index|id` key for older pages. 404 if the thread is not visible.

### `GET /v1/threads/{id}/runs?limit=50` → 200

Response: `Run[]` belonging to the thread, oldest first. 404 if the thread is
not visible.

### `POST /v1/attachments` → 201

Multipart upload (`file` required, optional `caption`). Operator role.
Persists bytes in the object store and returns metadata:

```json
{
  "id": "01HZ...",
  "tenant_id": "default",
  "run_id": null,
  "message_id": null,
  "media_type": "image/png",
  "filename": "chart.png",
  "size_bytes": 1234,
  "sha256": "…",
  "caption": null,
  "url": "/v1/attachments/01HZ...",
  "created_at": "…",
  "updated_at": "…"
}
```

`GET /v1/attachments/{id}` returns the same metadata. `GET /v1/attachments/{id}/content`
streams the binary. Cross-tenant ids return 404. Max size:
`AGENTFLOW_ATTACHMENT_MAX_BYTES` (default 10 MiB).

### `POST /v1/runs` → 202

Request:

```json
{
  "agent_id": "01HZ...",
  "input": {
    "prompt": "hi",
    "attachments": [{ "id": "01HZ..." }]
  },
  "metadata": {},
  "adapter": "echo",
  "thread_id": "01HZ..."
}
```

`input.attachments` may be a list of ids or `{ "id": "…" }` objects referencing
previously uploaded attachments. Missing / cross-tenant ids → 404.

`metadata`, `adapter`, and `thread_id` are optional. When `adapter` is omitted
the agent's default adapter is used. When `thread_id` is set, the run is linked
to that thread and the worker seeds prior thread turns into
`AdapterContext.thread_messages` (window-trimmed). Returns 404 if the thread is
missing, belongs to another tenant/agent, or is otherwise not visible.

The server replaces the reserved `_agentflow`
metadata namespace and records the agent's current version as
`_agentflow.agent_version`; client-supplied values in that namespace are never
trusted.

The Python worker resolves a pinned run through
`agent_id + _agentflow.agent_version` and executes the corresponding immutable
`AgentVersion.config` snapshot. A pinned run fails explicitly if that snapshot
is missing. Only legacy runs without a version pin fall back to the agent's
current config.

When the agent's `config.quota` is active and `enforce` is true, returns **429**
if the current UTC period already meets or exceeds `max_tokens` /
`max_cost_usd`.

Response: a full `Run` record. The run is created with status `pending` and
a background job is dispatched to a worker; the response returns before the
adapter has finished. Clients should poll `/v1/runs/{id}` or subscribe to
`/v1/events/{id}` for terminal status.

Returns 404 if the agent does not exist.

### `GET /v1/runs?limit=50` → 200

Response: `Run[]` ordered by `created_at` descending. `limit` clamps to a
sensible upper bound on the server (default 50).

### `GET /v1/runs/{id}` → 200

Response: a `Run` populated with `steps`, a **preview** of `messages` (most
recent *K*, default 50), and `checkpoints`. When older messages exist,
`messages_truncated` is `true`; use `GET /v1/runs/{id}/messages` to page
backward. 404 if missing.

### `GET /v1/runs/{id}/messages?cursor=&limit=50` → 200

Cursor-paginated run transcript in ascending `index` order. Omit `cursor` to
fetch the newest page; pass `next_cursor` from a prior response to load older
messages (`index` exclusive upper bound). `limit` clamps on the server
(default 50, max 200).

Response:

```json
{
  "items": [/* Message */],
  "next_cursor": 12,
  "has_more": true
}
```

404 if the run does not exist.

### `POST /v1/runs/{id}/cancel` → 204

Signals the worker to cancel the run. Idempotent; returns 204 whether or not
the run is already in a terminal state. Returns 404 if the run does not exist.

Each call appends a `RunAuditEvent` with `action=cancel` and the caller's
`actor_subject` / `actor_role` (API key prefix or OIDC subject).

### `POST /v1/runs/{id}/retry` → 202

Re-queues a **failed** run for another worker attempt. The latest checkpoint is
used when present; pass an explicit index to resume from an older snapshot.

Request (optional body):

```json
{
  "checkpoint_index": 0
}
```

Response: a full `Run` record with status `pending` (worker will transition to
`running`). Returns **404** if the run does not exist, **409** if status is not
`failed` or the checkpoint index is missing, **429** if the agent's enforced
quota is already exhausted.

### `POST /v1/runs/{id}/resume` → 202

Continues a run in **`waiting_human`** after human approval. The optional body
is merged into the run's persisted `input` and forwarded to the adapter via
resume metadata.

Request (optional body):

```json
{
  "input": { "approval": "approved" }
}
```

Response: a full `Run` record with status `pending`. Returns **404** if missing,
**409** if status is not `waiting_human`.

Each successful resume appends a `RunAuditEvent` with `action=resume`. The
`detail` object may include `checkpoint_index` and the human `input` payload.

### `GET /v1/runs/{id}/audit` → 200

Lists cancel/resume audit events for the run in ascending time order. Requires
`viewer` or higher. Returns **404** if the run is missing or outside the
caller's tenant / project / agent scope.

```json
[
  {
    "id": "01H…",
    "tenant_id": "acme",
    "run_id": "01H…",
    "action": "cancel",
    "actor_subject": "ops-user",
    "actor_role": "operator",
    "detail": {},
    "created_at": "2026-09-11T06:00:00Z"
  }
]
```

### `POST /v1/batches` → 202

Creates 1–100 Runs for one Agent from distinct inputs and dispatches them
through the normal worker queue. Shared optional `adapter` / `metadata` apply
to every item; per-item `input` is required.

Request:

```json
{
  "agent_id": "01HZ...",
  "items": [
    {"input": {"prompt": "a"}},
    {"input": {"prompt": "b"}, "metadata": {"label": "b"}}
  ],
  "adapter": "echo",
  "metadata": {"source": "nightly"}
}
```

Response:

```json
{
  "id": "01HZ...",
  "agent_id": "01HZ...",
  "status": "pending",
  "total": 2,
  "completed": 0,
  "run_ids": ["01HZ...A", "01HZ...B"],
  "created_at": "2026-09-11T06:00:00+00:00"
}
```

`status` is `pending` while every Run is still `pending`, `completed` when
every Run is terminal (`succeeded` / `failed` / `cancelled`), otherwise
`running`. Duplicate empty `items` → **422**. Missing Agent → **404**. Cap is
100 items to avoid flooding the queue.

Each created Run pins `_agentflow.agent_version` and `_agentflow.batch_id`.

### `GET /v1/batches?limit=50` → 200

Response: `Batch[]` ordered by `created_at` descending.

### `GET /v1/batches/{id}` → 200

Current batch progress (recomputes `status` / `completed` from Run rows).
404 if missing.

### `GET /v1/batches/{id}/runs` → 200

Response: `Run[]` for the batch, in creation order. Header rows only (no
steps / messages / checkpoints). 404 if the batch is missing.

### `POST /v1/schedules` → 201

Creates a recurring Run schedule for an Agent. Provide **exactly one** of
`cron` (5-field minute cron in `timezone`, default `UTC`) or
`interval_seconds` (≥ 60).

Request:

```json
{
  "agent_id": "01HZ...",
  "name": "hourly-digest",
  "cron": "0 * * * *",
  "timezone": "UTC",
  "input": {"prompt": "summarize"},
  "metadata": {},
  "adapter": null,
  "enabled": true
}
```

Response: a full `Schedule` including `next_run_at`. Invalid cron / missing
timing field / both timing fields → **422**. Missing Agent → **404**.

### `GET /v1/schedules?limit=50` → 200

Response: `Schedule[]` ordered by `created_at` descending.

### `GET /v1/schedules/{id}` → 200

404 if missing.

### `PATCH /v1/schedules/{id}` → 200

Partial update of `name`, `cron`, `interval_seconds`, `timezone`, `input`,
`metadata`, `adapter`, or `enabled`. Recomputes `next_run_at` when timing
fields change. Clearing the only timing field or setting both → **422**.

### `DELETE /v1/schedules/{id}` → 204

Deletes the schedule. Idempotent for missing ids within the tenant? No —
missing → **404**. In-flight Runs are not cancelled.

### `POST /v1/schedules/{id}/trigger` → 202

Fires one Run immediately from the schedule template without advancing the
cron/interval cursor when `advance` is false (default). Pass
`{"advance": true}` to also bump `next_run_at` / `last_run_at` as if the
sweeper had claimed it.

Response: the created `Run` (`pending`). Disabled schedules still accept an
explicit trigger. 404 if missing.

### `GET /v1/schedules/{id}/runs?limit=50` → 200

Runs tagged with `_agentflow.schedule_id = {id}`, newest first. 404 if the
schedule is missing.

The Python worker periodically claims due schedules (`enabled` and
`next_run_at ≤ now`), creates a Run, enqueues it, and advances `next_run_at`.
Fired Runs pin `_agentflow.schedule_id` and `_agentflow.agent_version`.

### `POST /v1/run-comparisons/preview` → 200

Returns a read-only summary comparison of two terminal runs. It does not
persist a comparison or execute either run again.

Request:

```json
{
  "baseline_run_id": "01HZ...A",
  "candidate_run_id": "01HZ...B"
}
```

Both runs must exist, have different IDs, belong to the same Agent, and be in
`succeeded`, `failed`, or `cancelled`. The response contains each Run's ID,
Agent ID, pinned AgentVersion, status and error, plus boolean flags indicating
whether the version, status, error, input or output changed. A `null` version
identifies a historical Run without a version pin. Output changes are
diagnostic only and do not fail regression cases.

The endpoint intentionally does not compute field-level JSON changes, align
Steps, or aggregate token, cost and latency metrics. Those records remain
available from the normal Run read endpoint.

Returns **404** when either run is missing, **409** while either run is not
terminal, and **422** for identical run IDs or runs owned by different agents.

### `POST /v1/regression-executions` → 202

Starts an ephemeral regression execution from 1–100 terminal baseline Runs.
All baselines must belong to the same Agent. The Java API resolves that
Agent's current immutable version snapshot once, copies each baseline input
into a new candidate Run pinned to that one version, and dispatches the
candidates through the normal Python Worker queue.

Request:

```json
{
  "baseline_run_ids": ["01HZ...A", "01HZ...B"]
}
```

Candidate version metadata is server-owned and cannot be supplied by the
client. Duplicate IDs are rejected and a request is limited to 100 Runs to
avoid accidentally flooding the worker queue.

The response contains one temporary `execution_id`, the fixed candidate Agent
version, total/completed counts, and baseline/candidate Run ID pairs. The
execution manifest is JSON stored at
`agentflow:regression:execution:{execution_id}` in Redis and expires after 30
days. Runs, Steps, outputs, metrics, and AgentVersion snapshots remain in
Postgres. No regression database table is created.

Returns **404** if a baseline Run or current AgentVersion snapshot is missing,
**409** if a baseline is non-terminal, **422** for duplicate IDs or mixed
Agents, and **503** if the temporary Redis manifest cannot be stored.

### `GET /v1/regression-executions/{execution_id}` → 200

Loads the Run pairs from Redis, reads candidate Run states from Postgres, and
returns current progress. Redis is not treated as the source of truth for Run
status. Overall status is `pending`, `running`, or `completed`, with only total
and completed counts returned. Failed and cancelled candidates are terminal
and therefore count as completed cases.

Returns **404** when the manifest is missing or has expired.

### `GET /v1/regression-executions/{execution_id}/results` → 200

Available after every candidate Run is terminal. Each pair is evaluated with
the existing Run-comparison service. A case passes when status and error are
unchanged; output differences remain diagnostic and do not fail LLM-backed
cases. The response includes per-case pass/fail reasons and total passed and
failed counts; callers can use the standalone comparison endpoint for the
simple version, status, error, input and output change summary.

Returns **409** while any candidate Run is non-terminal and **404** when the
manifest is missing or expired. Results are computed from Postgres on demand;
they are not persisted separately.

### `GET /v1/events/{run_id}` → 200 `text/event-stream`

Server-Sent Events stream of `RunEvent` records. Stays open until the run
reaches a terminal state (`run.completed`, `run.failed`, `run.cancelled`) or
the client disconnects. The server sends `event: ping` heartbeats roughly
every 15 seconds.

On reconnect, send the standard `Last-Event-ID` header or `?last_event_id=`
query parameter to replay missed events before resuming the live stream. Each
persisted frame includes an SSE `id` field; the log is stored in Redis Stream
`agentflow:run:{run_id}:log` (or in-memory when Redis is unset).

Each SSE frame uses the event type as the SSE `event` field and the JSON
payload below as `data`:

```json
{
  "type": "step.started",
  "run_id": "01HZ...",
  "at": "2026-05-13T06:00:00+00:00",
  "data": { "index": 0, "node": "plan" }
}
```

The supported `type` values are:

`run.created`, `run.started`, `run.completed`, `run.failed`, `run.cancelled`,
`run.waiting_human`,
`step.started`, `step.updated`, `step.completed`, `step.failed`, `token.delta`,
`message.created`, `tool_call.started`, `tool_call.completed`,
`checkpoint.created`, `log`.

`token.delta` is SSE-only (not persisted). Payload:

```json
{ "step_index": 0, "delta": "Hel", "role": "assistant", "part": "text" }
```

`part` discriminates fine-grained streams: `"text"` (default, visible reply),
`"reasoning"` (model thinking / chain-of-thought), or `"attachment"` (multimodal
file announcement; payload may include an `attachment` object). Finished
reasoning is persisted as a `message.created` with `extra.kind = "reasoning"`;
finished attachments as `extra.kind = "attachment"` plus
`extra.attachments` refs. Live deltas remain ephemeral.

`step.updated` flushes deferred metrics on a running step (tokens, latency)
before `step.completed`:

```json
{ "index": 0, "tokens_in": 42, "tokens_out": 128, "cost_usd": 0.00012, "latency_ms": 1200 }
```

`tool_call.started` / `tool_call.completed` share a stable ``call_id`` (ULID,
also the persisted ``ToolCall.id``) so parallel or same-name invocations
within one step associate correctly:

```json
{ "step_index": 0, "name": "echo", "arguments": { "text": "hi" }, "call_id": "01HZ..." }
```

```json
{ "step_index": 0, "name": "echo", "call_id": "01HZ...", "result": { "text": "hi" }, "error": null, "latency_ms": 12 }
```

Adapters should pass the ``call_id`` returned from ``emit_tool_call_started``
into ``emit_tool_call_completed``. When ``call_id`` is omitted on completed,
the runtime falls back to the oldest incomplete call with a matching name.

``message.created`` — adapters emit ``step_index``; the runtime resolves it to
the persisted ``step_id`` (nullable when omitted). Broadcast payload:

```json
{
  "role": "assistant",
  "content": "hello",
  "step_index": 0,
  "index": 3,
  "step_id": "01HZ...",
  "extra": {}
}
```

### Outbound webhooks (push)

When the runtime is configured with `AGENTFLOW_WEBHOOK_URLS`, the process that
finalises a run (the Python worker in queue mode, the API in inline mode)
POSTs the run's outcome to every listed URL. Only four event types are pushed:
`run.completed`, `run.failed`, `run.cancelled` and `run.waiting_human` (the
last one is the human-approval notification). Step/message/token events stay
SSE-only.

The request body is byte-for-byte the SSE frame JSON above (`type`, `run_id`,
`at`, `data`), so a receiver can reuse its SSE payload parser. Headers:

| Header | Value |
| --- | --- |
| `Content-Type` | `application/json` |
| `X-AgentFlow-Event` | the event `type` |
| `X-AgentFlow-Delivery` | ULID, identical across retries of the same event; de-duplicate on it |
| `X-AgentFlow-Signature` | `sha256=<hex HMAC-SHA256(secret, raw body)>`; only when `AGENTFLOW_WEBHOOK_SECRET` is set |

Delivery semantics: any 2xx response is treated as delivered. Other statuses
and transport errors are retried with exponential backoff (0.5s, 1s, 2s, …)
up to `AGENTFLOW_WEBHOOK_MAX_ATTEMPTS` per URL, then logged as
`webhook.dropped` and discarded. Delivery is asynchronous and never delays or
fails the run. Bounds: at most 16 POSTs in flight per process and 1000
pending deliveries (further events are dropped with `webhook.overflow`); on
shutdown the process waits up to 10 seconds for in-flight deliveries. Log
lines show URLs without userinfo, query or fragment. Receivers should be idempotent and verify the signature with a
constant-time compare:

```python
import hashlib, hmac
expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
ok = hmac.compare_digest(expected, request.headers["X-AgentFlow-Signature"])
```

Subscriptions are process-wide configuration, not per-tenant resources; the
payload carries `run_id` only, so tenant/agent filtering happens on the
receiving side (fetch `GET /v1/runs/{id}` with a tenant-scoped key).

### `POST /v1/runs/{run_id}/erase` → 200

Admin-only GDPR-style erasure of run working memory: deletes all ``Message`` and
``Checkpoint`` rows, clears ``output`` and ``_resume`` metadata, and drops the
Redis event replay stream. Step rows are kept for audit. Returns **409** while
the run is ``pending`` or ``running``.

```json
{ "run_id": "01HZ...", "messages_deleted": 12, "checkpoints_deleted": 4 }
```

### `POST /v1/organization/erase` → 200

Admin-only tenant-wide erasure for the authenticated ``tenant_id``.

```json
{
  "tenant_id": "default",
  "runs_processed": 42,
  "messages_deleted": 900,
  "checkpoints_deleted": 120
}
```

### `POST /v1/retention/purge` → 200

Admin-only TTL purge for terminal runs older than
``AGENTFLOW_DATA_RETENTION_TENANT_TTL_DAYS`` (0 = disabled). The Python worker
also runs this sweep in the background when TTL is configured.

```json
{
  "tenant_id": "default",
  "runs_purged": 5,
  "messages_deleted": 80,
  "checkpoints_deleted": 10
}
```

Optional body: ``{ "tenant_id": "default", "dry_run": false }``.

### `GET /v1/memories?q=&scope=&kind=&thread_id=&agent_id=&limit=20` → 200

Viewer. Tenant-scoped memory search over ``memory_items``. ``q`` ranks by
``pgvector`` cosine similarity when an embedding client is configured, and by
recency + token overlap (CJK-aware) otherwise. ``limit`` caps at 50. Expired
rows are excluded. ``kind`` accepts ``episode``, ``fact``,
``document_chunk``, ``procedure``.

```json
[
  {
    "id": "01HZ...",
    "tenant_id": "default",
    "scope": "thread",
    "kind": "episode",
    "content": "outcome=succeeded\ninput: ...",
    "source_run_id": "01HZ...",
    "metadata": { "outcome": "succeeded" },
    "expires_at": null,
    "created_at": "2026-12-17T03:00:00+00:00",
    "score": 0.83
  }
]
```

### `POST /v1/memories` → 201

Operator. Manually store one memory row (``kind`` defaults to ``fact``).
``scope`` is inferred from ``thread_id`` / ``agent_id`` when omitted; a
scope-specific id is mandatory. ``content`` is 1–8000 characters. Rejects
invalid kind/scope with **422**.

```json
{ "content": "user prefers Chinese", "kind": "fact", "scope": "user", "user_id": "u-1" }
```

### `DELETE /v1/memories/{id}` → 204

Operator. Forget one row; **404** if the id is not in the caller's tenant.

### `POST /v1/memories/documents` → 201

Operator. Split a text document into ``kind=document_chunk`` rows. The
pipeline is identical on the Java API and the Python worker: paragraphs and
sentences are greedily packed into ``chunk_size``-character chunks with
``overlap`` characters carried over; a single overlong segment is hard-windowed.
CJK has no word boundaries, so lengths are counted in characters.

```json
{
  "content": "回滚手册：执行 ROLLBACK-77 ...\n\n监控手册：...",
  "filename": "runbook.txt",
  "scope": "agent",
  "agent_id": "01HZ...",
  "chunk_size": 800,
  "overlap": 100,
  "expires_at": null
}
```

Response:

```json
{
  "document_id": "01HZ...",
  "filename": "runbook.txt",
  "scope": "agent",
  "chunk_count": 3,
  "item_ids": ["01HZ...", "01HZ...", "01HZ..."]
}
```

Constraints: ``content`` ≤ 200000 characters, ``chunk_size`` 1–4000,
``0 ≤ overlap < chunk_size``, at most 200 chunks; invalid input → **422**.
Every chunk carries ``metadata.document_id``, ``filename``, ``chunk_index``,
``chunk_count`` and ``source: "document_ingest"``. When an embedding client is
configured the Python worker also fills ``memory_items.embedding``; the Java
API leaves it null and the row stays searchable via token overlap. On the next
Run, ``EpisodeService.recall`` injects the top-3 episodes **and** document
chunks as a system turn and records ``Message.extra.memory_hit_ids`` for audit.

### `GET /v1/memories/documents` → 200

Viewer. Aggregated document summaries for the caller's tenant.

```json
[
  {
    "document_id": "01HZ...",
    "filename": "runbook.txt",
    "scope": "agent",
    "chunk_count": 3,
    "created_at": "2026-12-17T03:00:00+00:00"
  }
]
```

### `DELETE /v1/memories/documents/{document_id}` → 204

Operator. Delete every chunk of one document; **404** when the document does
not belong to the caller's tenant. Tenant-wide erasure also drops chunk rows
through the existing ``EpisodeErasureHook``.

## Schemas

### `Agent`

```ts
{
  id: string;
  tenant_id: string;
  project_id: string | null;
  name: string;
  description: string | null;
  adapter: string;
  config: Record<string, unknown>;
  version: number;
  created_at: string;
  updated_at: string;
}
```

`tenant_id` is assigned from the caller's API key (or `"default"` when auth
is disabled). Agent `name` is unique **per tenant**.

Optional `config.quota` enables Agent-level token / cost budgets:

```json
{
  "quota": {
    "period": "month",
    "max_tokens": 1000000,
    "max_cost_usd": 25.0,
    "enforce": true
  }
}
```

`period` is `day` | `week` | `month` (UTC calendar buckets). Either limit may
be omitted for unlimited. With `enforce: true` (default), `POST /v1/runs`
and `POST /v1/runs/{id}/retry` return **429** once the current period is at
or over a limit. The Python worker accumulates usage into `agent_quota_usage`
on terminal run states (delta-safe across retries).

### `AgentQuotaStatus`

```ts
{
  agent_id: string;
  active: boolean;
  enforce: boolean;
  period: "day" | "week" | "month" | null;
  period_key: string | null;
  period_start: string | null;
  period_end: string | null;
  max_tokens: number | null;
  max_cost_usd: number | null;
  used_tokens: number;
  used_tokens_in: number;
  used_tokens_out: number;
  used_cost_usd: number;
  run_count: number;
  remaining_tokens: number | null;
  remaining_cost_usd: number | null;
  exceeded: boolean;
}
```

### `AgentVersion`

```ts
{
  id: string;
  agent_id: string;
  version: number;
  description: string | null;
  adapter: string;
  config: Record<string, unknown>;
  note: string | null;
  created_at: string;
}
```

### `AgentVersionDiff`

```ts
{
  from_version: number;
  to_version: number;
  adapter: { from: string; to: string } | null;
  description: { from: string | null; to: string | null } | null;
  config: {
    added: Record<string, unknown>;
    removed: Record<string, unknown>;
    changed: Record<string, { from: unknown; to: unknown }>;
  };
}
```

### `Run`

```ts
{
  id: string;
  tenant_id: string;
  project_id: string | null;
  agent_id: string;
  adapter: string;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled" | "waiting_human";
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  steps: Step[];
  messages: Message[];
  messages_truncated?: boolean;
  checkpoints: Checkpoint[];
  usage: RunUsage;
}
```

### `RunUsage`

Aggregated token, cost, and structural metrics for a run. Computed from
`steps` when present; otherwise read from `metadata.usage` (written when the
run reaches a terminal state).

```ts
{
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_ms: number | null;
  step_count: number;
  failed_step_count: number;
  tool_call_count: number;
  failed_tool_call_count: number;
}
```

`step_count` / `tool_call_count` (and their failed counterparts) summarize
graph shape without opening the full step list — useful for run lists and
ops dashboards.
### `Step`

```ts
{
  id: string;
  index: number;
  node: string;
  status: RunStatus;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  error: string | null;
  latency_ms: number | null;
  tokens_in: number | null;
  tokens_out: number | null;
  cost_usd: number | null;
  tool_calls: ToolCall[];
  created_at: string;
  updated_at: string;
}
```

### `Message`

```ts
{
  id: string;
  index: number;
  step_id: string | null;
  role: "system" | "user" | "assistant" | "tool";
  name: string | null;
  content: string;
  tool_call_id: string | null;
  extra: Record<string, unknown>;  // kind?: "prompt_echo" | "reasoning" | …
  created_at: string;
}
```

`extra.kind = "reasoning"` marks a persisted reasoning / thinking block
(content is the full chain-of-thought). These rows stay on the Run transcript
for the console but are excluded from Thread L1 window seeding.

`extra.kind = "attachment"` marks a multimodal attachment message. Content is
a caption / filename summary; `extra.attachments` holds compact refs
(`id`, `media_type`, `filename`, `url`, `size_bytes`). Binary bytes stay in
object storage — `Message.content` is never multimodal JSON.

### `MessagePage`

```ts
{
  items: Message[];
  next_cursor: number | null;
  has_more: boolean;
}
```

### `ToolCall`

```ts
{
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  latency_ms: number | null;
}
```

### `Checkpoint`

```ts
{
  id: string;
  index: number;
  label: string | null;
  created_at: string;
}
```

### `MemoryItem`

One scoped L2/L3 memory row. ``episode`` rows are written by the worker on Run
completion; ``document_chunk`` rows by `POST /v1/memories/documents`; ``fact``
and ``procedure`` rows are manual or tool-written.

```ts
{
  id: string;
  tenant_id: string;
  project_id: string | null;
  agent_id: string | null;
  thread_id: string | null;
  user_id: string | null;
  scope: "thread" | "agent" | "project" | "user";
  kind: "episode" | "fact" | "document_chunk" | "procedure";
  content: string;
  source_run_id: string | null;
  metadata: Record<string, unknown>;
  expires_at: string | null;
  created_at: string;
  score?: number | null;
}
```

### `DocumentSummary`

```ts
{
  document_id: string;
  filename: string;
  scope: string;
  chunk_count: number;
  created_at: string | null;
}
```

### `RunAuditEvent`

Append-only cancel/resume governance record. Written by
`POST /v1/runs/{id}/cancel` and `POST /v1/runs/{id}/resume`; listed via
`GET /v1/runs/{id}/audit`.

```ts
{
  id: string;
  tenant_id: string;
  run_id: string;
  action: "cancel" | "resume";
  actor_subject: string;
  actor_role: "viewer" | "operator" | "admin";
  detail: Record<string, unknown>;  // e.g. checkpoint_index, input
  created_at: string;
}
```

## API ↔ worker protocol (internal)

The HTTP contract above is the only surface the frontend sees. Between the
Java API and the Python worker we use Redis as the broker:

- **Job queue** — Redis stream `agentflow:jobs:runs` (default). The API
  server pushes JSON job payloads with `XADD <stream> * payload <json>`;
  the worker consumes them with `XREADGROUP` inside the
  `agentflow-workers` consumer group and explicitly `XACK`s after the run
  reaches a terminal state. Pending entries left behind by a crashed
  worker are recovered with `XAUTOCLAIM`; entries that exceed
  `AGENTFLOW_JOB_STREAM_MAX_DELIVERIES` (default 5) are routed to the
  `agentflow:jobs:runs:dlq` stream and ACKed off the main stream.

  This gives the broker at-least-once semantics: a worker that dies
  mid-execute does not lose the job.

  Set `AGENTFLOW_JOBS_IMPL=list` on the Java side and
  `AGENTFLOW_REDIS_QUEUE_IMPL=list` on the Python worker to fall back to
  the `LPUSH` + `BRPOP` protocol (at-most-once).

  Payload (identical in both modes — the streams mode wraps it in a
  single-field map record `{"payload": "<json>"}` so Python's
  `RunJob.from_json` is reused unchanged):

  ```json
  {
    "run_id": "01HZ...",
    "agent_id": "01HZ...",
    "adapter": "echo",
    "enqueued_at": "2026-05-13T06:00:00+00:00"
  }
  ```

- **Cancel signal** — Redis key `agentflow:cancel:{run_id}` with value `"1"`
  and a 24h TTL. The API server writes the key on `POST /v1/runs/{id}/cancel`.
  The worker checks the key before starting the adapter and at each event
  emission; on the cancellation signal it stops the adapter and writes
  `RunStatus.CANCELLED`.

- **Event bus** — Redis pub/sub channel `agentflow:run:{run_id}` for live
  delivery, plus Redis Stream `agentflow:run:{run_id}:log` for durable
  `Last-Event-ID` replay. The worker `XADD`s persisted events (skipping
  ephemeral `token.delta`) then `PUBLISH`es an `{id, event}` envelope. The
  API server replays the stream on subscribe/reconnect, then forwards live
  pub/sub frames to SSE clients.

- **State of truth** — Postgres. All run/step/message/tool_call/checkpoint
  rows are written by the worker; the API server reads them on GET endpoints.
  Only `Run.status = pending|cancelled` may be written by the API, and only
  before the worker picks up the job.
