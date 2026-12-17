# Data model

Hivemind stores every adapter execution in a small set of tables. The shape
is deliberately framework-agnostic so a single UI and SDK can render any
agent system.

## Entities

```mermaid
erDiagram
    Project ||--o{ Agent : contains
    Agent ||--o{ Run : has
    Agent ||--o{ AgentVersion : versions
    Agent ||--o{ Thread : has
    Agent ||--o{ AgentQuotaUsage : tracks
    Thread ||--o{ Run : contains
    Agent ||--o{ RunSchedule : schedules
    Agent ||--o{ RunBatch : batches
    RunBatch ||--o{ Run : contains
    RunSchedule ||--o{ Run : fires
    Run ||--o{ Step : has
    Run ||--o{ Message : has
    Run ||--o{ Checkpoint : has
    Run ||--o{ Attachment : has
    Run ||--o{ RunAuditEvent : audits
    Thread ||--o{ MemoryItem : scoped
    Agent ||--o{ MemoryItem : scoped
    MemoryItem }o--o| Run : source
    Step ||--o{ ToolCall : has
    Step }o--|| Message : "optional step_id"
    Message ||--o{ Attachment : "optional message_id"

    Project {
        string id PK
        string tenant_id
        string name UK
        string description
    }
    Agent {
        string id PK
        string tenant_id
        string project_id FK
        string name UK
        string adapter
        json config
        int version
    }
    AgentQuotaUsage {
        string id PK
        string tenant_id
        string agent_id FK
        string period
        string period_key
        int tokens_in
        int tokens_out
        float cost_usd
        int run_count
    }
    AgentVersion {
        string id PK
        string agent_id FK
        int version
        string adapter
        json config
        string note
    }
    Thread {
        string id PK
        string tenant_id
        string project_id
        string agent_id FK
        string user_id
        string title
    }
    Run {
        string id PK
        string tenant_id
        string project_id
        string agent_id FK
        string thread_id FK
        string adapter
        string status
        json input
        json output
        text error
        json metadata
    }
    Step {
        string id PK
        string run_id FK
        int index
        string node
        string status
        json input
        json output
        text error
        int latency_ms
        int tokens_in
        int tokens_out
        float cost_usd
    }
    Message {
        string id PK
        string run_id FK
        string step_id FK
        int index
        string role
        string name
        text content
        string tool_call_id
        json extra
    }
    ToolCall {
        string id PK
        string step_id FK
        string name
        json arguments
        json result
        text error
        int latency_ms
    }
    Checkpoint {
        string id PK
        string run_id FK
        int index
        string label
        json state
    }
    Attachment {
        string id PK
        string tenant_id
        string run_id FK
        string message_id FK
        string media_type
        string filename
        string storage_key
        int size_bytes
        string sha256
        text caption
    }
    RunAuditEvent {
        string id PK
        string tenant_id
        string run_id FK
        string action
        string actor_subject
        string actor_role
        json detail
    }
    RunSchedule {
        string id PK
        string tenant_id
        string project_id
        string agent_id FK
        string name
        string cron
        int interval_seconds
        string timezone
        json input
        json metadata
        string adapter
        bool enabled
        datetime next_run_at
        datetime last_run_at
        string last_run_id
    }
    RunBatch {
        string id PK
        string tenant_id
        string project_id
        string agent_id FK
        json run_ids
    }
    MemoryItem {
        string id PK
        string tenant_id
        string project_id FK
        string agent_id FK
        string thread_id FK
        string user_id
        string scope
        string kind
        text content
        vector embedding
        string source_run_id FK
        json metadata
        datetime expires_at
        datetime created_at
    }
```

## Status state machine

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running : start_run
    running --> succeeded : adapter returns success
    running --> failed : adapter raises / returns failed
    running --> cancelled : cancel_run
    running --> waiting_human : adapter pauses for approval
    waiting_human --> running : resume
    waiting_human --> cancelled : cancel_run
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
```

## Design notes

- **`tenant_id` is the organization id.** Projects belong to one organization;
  agents and runs persist their `project_id` so authorization remains stable
  across the Run lifecycle. A key can be organization-, project-, or
  Agent-scoped; inaccessible sibling resources return 404.
- **`Agent.version`** is a monotonic integer. Each bump also writes an
  immutable ``agent_versions`` snapshot (adapter + config + description).
  Restore creates a new version rather than rewriting history.
- **`Agent.config.quota`** optionally caps token and/or USD cost per UTC
  `day` / `week` / `month`. Usage accumulates in ``agent_quota_usage``;
  enforced creates return HTTP 429. See [api-contract.md](api-contract.md).
- **`metadata` is a JSON column** named `metadata_` in Python because
  `metadata` is reserved on `DeclarativeBase`. The column on disk is still
  `metadata`.
- **`Checkpoint.state` is opaque to the runtime.** Each adapter decides how
  to encode resumable state (LangGraph snapshot bytes encoded as JSON,
  AutoGen conversation, custom state machines).
- **`Step.index` is monotonic per run.** Use it for ordering instead of
  `created_at` so retries and replays stay stable.
- **`Message.step_id` is optional** so an adapter can attach a message to a
  specific node tick when it makes sense, while keeping the run-level
  ordering authoritative.
- **`Message.extra.kind = "reasoning"`** persists a finished thinking block
  (content = full reasoning text). Live chunks use SSE `token.delta` with
  `part: "reasoning"` and are not written to Redis replay or Postgres.
- **`Message.extra.kind = "attachment"`** persists multimodal attachment refs
  (`extra.attachments`). Bytes live in object storage keyed by
  `attachments.storage_key`; `Message.content` stays plain text (caption).
  Live announcements use SSE `token.delta` with `part: "attachment"`.
- **`Thread` groups Runs for L1 short memory.** `Run.thread_id` is optional;
  when set, the worker seeds `AdapterContext.thread_messages` from prior runs
  in the same thread (window-trimmed). Messages remain Run-scoped rows.
- **`RunAuditEvent` records cancel/resume actors.** Append-only rows store
  `actor_subject` (API key prefix or OIDC subject), `actor_role`, and optional
  `detail` (checkpoint index / human input). They survive message/checkpoint
  erasure so governance questions remain answerable after a transcript wipe.
- **`RunSchedule` fires Runs on a cron or fixed interval.** Exactly one of
  `cron` (5-field UTC minute cron) or `interval_seconds` (≥ 60) is set. The
  worker sweeper claims due rows (`next_run_at ≤ now`, `enabled`) and creates
  a normal Run, tagging `_agentflow.schedule_id` in metadata.
- **`RunBatch` fans out many inputs into independent Runs.** `run_ids` is the
  ordered list of created Run ids; progress is derived from those Run rows.
  Each candidate is tagged with `_agentflow.batch_id`.
- **`MemoryItem` is the scoped L2/L3 memory row.** `scope` is one of
  `thread` / `agent` / `project` / `user` and the matching scope id is required;
  every query filters by `tenant_id`. `kind` is one of `episode` (written on
  Run completion), `fact`, `document_chunk`, `procedure`. `embedding` is a
  `pgvector` column (in-process cosine on SQLite); when no embedding client is
  configured it stays null and ranking falls back to recency + token overlap.
- **`document_chunk` rows come from the ingest pipeline.**
  `POST /v1/memories/documents` splits text into overlapping character-bounded
  chunks and stamps `metadata.document_id`, `filename`, `chunk_index`,
  `chunk_count` and `source`. There is no separate document table: listing and
  deletion aggregate or filter by `metadata.document_id`. The next Run recalls
  chunks together with episodes and audits the ids in
  `Message.extra.memory_hit_ids`.
- **`EpisodeErasureHook` covers MemoryItem rows.** Run-level and tenant-level
  erasure drop `source_run_id` / `tenant_id` matches, so document chunks are
  not an audit blind spot. Expired rows (`expires_at`) are excluded from search
  and purged by retention.
- **`ToolCall.id` is the lifecycle association key.** SSE
  ``tool_call.started`` / ``tool_call.completed`` carry the same ``call_id``
  (equal to ``ToolCall.id``) so parallel or same-name tool invocations within
  one step do not clobber each other.

## Indexes

| Index | Purpose |
| --- | --- |
| `uq_agents_tenant_name` | unique agent name per tenant |
| `ix_agents_tenant_id` | list agents for a tenant |
| `ix_agents_project_id` | apply project-scoped access to agents |
| `uq_agent_quota_usage_period` | one usage row per agent + period bucket |
| `ix_agent_quota_usage_agent_id` | look up quota counters by agent |
| `ix_agent_quota_usage_tenant_id` | filter quota rows by tenant |
| `uq_projects_tenant_name` | unique project name per organization |
| `ix_projects_tenant_id` | list projects for an organization |
| `ix_runs_tenant_id` | filter runs by tenant |
| `ix_runs_project_id` | apply project-scoped access to runs |
| `ix_runs_thread_id` | list / join runs by conversation thread |
| `ix_threads_tenant_id` | list threads for a tenant |
| `ix_threads_tenant_agent` | filter threads by tenant + agent |
| `ix_threads_agent_id` | cascade / lookup threads by agent |
| `ix_runs_tenant_created` | tenant-scoped recent runs |
| `ix_runs_status` | filter pending / running runs from a worker |
| `ix_runs_agent_id` | list runs for an agent |
| `ix_steps_run_index` | render the step timeline in O(log n) |
| `ix_messages_run_index` | stream messages in order |
| `ix_tool_calls_step` | render tool calls inside a step |
| `ix_checkpoints_run_index` | replay from the latest checkpoint |
| `ix_attachments_tenant_id` | tenant-scoped attachment lookup |
| `ix_attachments_run_id` | list attachments for a run / erase |
| `ix_attachments_storage_key` | unique object-store key |
| `ix_run_audit_events_tenant_id` | tenant-scoped audit listing |
| `ix_run_audit_events_run_id` | list audit events for a run |
| `ix_run_audit_events_run_created` | order audit events for a run |
| `ix_agent_versions_agent_id` | list version history for an agent |
| `ix_memory_items_tenant` | tenant-scoped memory search |
| `ix_memory_items_tenant_thread` | recall within a thread |
| `ix_memory_items_source_run` | erase episodes when a run is erased |
| `uq_agent_versions_agent_version` | one snapshot per (agent, version) |
| `ix_run_schedules_tenant_id` | list schedules for a tenant |
| `ix_run_schedules_due` | worker sweeper: enabled + next_run_at |
| `ix_run_batches_tenant_id` | list batches for a tenant |
