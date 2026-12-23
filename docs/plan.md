# Hivemind 后续开发计划

架构与数据模型见 [architecture.md](architecture.md) 与 [data-model.md](data-model.md)。

**最后核对：** 2026-12-17（对照 `upstream/main` @ 995fa50cb 与代码逐项复核；替换了 2026-09-16 之后已过时的 OIDC、审批 UI、M2 记忆与「建议下一步」状态）

## 优化方向

按投入产出比排序：

1. ~~**事件总线持久化。**~~ 已用 Redis Stream `agentflow:run:{run_id}:log` 做 durable replay；pub/sub 仍负责 live 投递；支持 `Last-Event-ID` 重放。
2. ~~**队列 / LLM / Run OTel 指标。**~~ 已导出 `agentflow.queue.*`（stream_length / lag / pending / backlog / consumer_delay / dlq_length）、`agentflow.worker.*`（utilization / in_flight / capacity）、`agentflow.llm.*`、`agentflow.run.outcomes`、`agentflow.step.*`、`agentflow.tool.*`；面板见 `docker/grafana/dashboards/agentflow-observability.json`。**背压仍缺**：只有 `worker/monitor.py` 的 lag / depth / p95 告警与按队列延迟扩缩 worker，没有入队限流或生产者背压。
3. ~~**控制台调试体验。**~~ 已完成：`StepTimeline`、`frontend/components/` 下独立 ToolCall 检查面板（Phase 2 已验收）。
4. ~~**LangGraph adapter 扩展。**~~ 更多 graph 模式、MCP 工具协议集成（`mcp` adapter + `AdapterToolSurface` bridge）。
5. **双向流式传输。** WebSocket / WebTransport + SSE 降级，支持双向取消与审批。现状仍是**单向 SSE**（`backend/app/api/v1/events.py`、Java `EventStreamService`）+ `Last-Event-ID` 重放；无 WebSocket / WebTransport 实现。
6. **Agent Memory。** L0 瘦身、L1 Thread、L2 情景摘要、pgvector 语义检索与文档切分 ingest 均已落地；剩控制台 Memory inspector 与 M3 治理/评测；详见下方专项。

## 可引入的先进技术

| 领域         | 候选方案                                             | 价值                                                               | 状态（2026-12-17） |
| ------------ | ---------------------------------------------------- | ------------------------------------------------------------------ | ------------------ |
| 长任务编排   | Temporal、Restate                                    | 超越 Redis ACK 的 durable timer、saga、人工审批                    | Temporal 已接入（`backend/app/worker/temporal/`、Java `TemporalWorkflowClient`） |
| LLM 可观测   | Langfuse、Arize Phoenix、OTel GenAI                  | 在现有 Step/Message 之上做 trace 与 eval                           | 未引入，现有 OTel 指标 + 回归套件覆盖 |
| 工具协议     | MCP                                                  | 标准化 adapter 工具面                                              | 已落地（`mcp` adapter + `AdapterToolSurface` bridge） |
| 向量 / 记忆  | pgvector（首选，与现有 Postgres 同库）、可选 LanceDB | 语义检索与长期记忆；**不得**把记忆塞进某个 adapter 的 checkpointer | pgvector 已落地（`memory_items.embedding`、`app/db/vector.py`）；LanceDB 未采用 |
| 认证与多租户 | OIDC + `tenant_id`                                   | RBAC、审计、团队隔离                                               | OIDC resource server 已落地（[oidc.md](oidc.md)）；服务账号 API Key 动态签发仍缺 |
| SDK 生成     | OpenAPI → TS/Python                                  | Java、FastAPI、前端类型自动同步                                    | 已落地（Phase 3）  |
| 部署         | Helm、HPA                                            | 将 compose profile 产品化                                          | 已落地（`deploy/helm/agentflow/`、`deploy/terraform/`） |

## 路线图

### Phase 2 收尾 — 可观测性与运行控制（2026 Q2）

**目标：** 控制台调试闭环、事件可靠性与运行时指标。

- [x] Step 时间线组件（节点延迟与状态流转）
- [x] 独立 ToolCall 检查面板（参数/结果/错误结构化浏览）
- [x] SSE 事件重放（`Last-Event-ID` / 持久化 event log）
- [x] 队列深度、worker 利用率导出为 OTel/Prometheus 指标
- [x] p95 耗时仪表盘与告警
- [x] LLM token/cost、Run 成功率、Step/ToolCall 指标 + Grafana 面板
- [x] RunUsage 扩展：step/tool 计数（控制台列表与详情）

**验收：** 控制台展示可视化时间线；断连 SSE 可补全事件；队列指标可在 Grafana 查看。

### Phase 3 — 可扩展性与 SDK（2026 Q3）

**目标：** 第三方框架与工具可插拔，无需 fork runtime。

- [x] Adapter 插件注册表（entry points / 动态加载）
- [x] 官方 adapter：AutoGen、CrewAI、PydanticAI，以及 OpenAI Agents SDK
- [x] MCP tool adapter
- [x] OpenAPI 规范 + Python/TypeScript SDK 自动生成
- [x] Webhook 出站事件（`run.completed` / `run.failed` / `run.cancelled` / `run.waiting_human`；`AGENTFLOW_WEBHOOK_URLS` + HMAC 签名 + 退避重试，见 `backend/app/runtime/webhooks.py`）
- [x] Agent 版本管理与配置 diff

**验收：** 新 adapter 以包形式发布；SDK 覆盖 create-run + subscribe-events；MCP 调用写入 ToolCall。

### Phase 4 — 生产与企业能力（2026 Q4）

**目标：** 多租户安全部署、治理与长任务。

- [x] OIDC 认证（resource server：JWT 校验、tenant claim、role/group → viewer/operator/admin 映射；见 [oidc.md](oidc.md)、`OidcTokenAuthenticator`、`AuthFilter`）
- [ ] 服务账号 API Key（动态签发 / 轮换 / 撤销）—— 目前只有静态配置的 `agentflow.auth.keys`，无签发 API 与生命周期管理
- [x] 简易 API Key 多租户 + RBAC（`tenant_id`、viewer/operator/admin）
- [x] RBAC：组织/项目/Agent 作用域
- [x] cancel/resume 审计
- [x] 人工审批 UI（`frontend/app/approvals/page.tsx`、`ApprovalPanel`、`ApprovalAudit`、`ApprovalsNavLink`；通知由 webhook `run.waiting_human` 覆盖；PR #108 已合入）
- [x] Temporal（或 Restate）集成超长 Run
- [x] Helm + Terraform；按队列延迟自动扩缩 worker
- [x] Agent 级 token/成本配额

**验收：** 双租户演示 ✅；审批门控生效 ✅（专门审批页 + 审计）；24h+ 工作流在 worker 重启后仍可恢复 ✅。**Phase 4 仅剩服务账号 API Key 动态管理。**

### Phase 5 — 智能层（2027）

**目标：** 在 runtime 之上提供 eval、记忆与路由，而非塞进 adapter。

- [x] Run 对比与回归套件
- [ ] Agent 记忆服务（M1 Thread ✅、M2 情景摘要 + pgvector 语义检索 + 注入审计 + 文档切分 ingest ✅；**剩控制台 Memory inspector、M3 治理与评测**）
- [x] 模型路由 / fallback 策略
- [x] 定时与批量 Run
- [x] 细粒度流式：推理块（`token.delta.part` + `Message.extra.kind=reasoning`）；多模态附件（`token.delta.part=attachment` + `attachments` 表 / 对象存储 + `Message.extra.kind=attachment`）

## Agent Memory 专项

现状（2026-12-17）已不再是「没有记忆子系统」：**L1 Thread、L2 情景摘要、L3 向量检索与文档切分 ingest 都已落地**，跨 Run 回忆与语义检索可用；`Message` / `Checkpoint` 仍只服务 Run 级可观测性与失败恢复。剩余缺口集中在**控制台 Memory inspector 与 M3 治理/评测**。Phase 5 原先的「对话 + 文档存储」按下面的分层逐期推进，而不是一次性大服务。

### 现状（代码事实）

| 已有                                               | 实际作用                                                                | 缺口                                                                                                |
| -------------------------------------------------- | ----------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `Message`（`backend/app/models/run.py`）           | 单次 Run 内有序 transcript；`role` 为 system/user/assistant/tool        | 无跨 Run 语义检索；`content` 仅 TEXT（Thread L1 已补跨 Run 窗口）                                   |
| `Checkpoint.state`                                 | 图控制态快照，供 retry/resume/Temporal 恢复                             | 已瘦身：不再内联 `messages`；`tool_results` 仍随 checkpoint 累积，长工具链需监控 `checkpoint_bytes` 指标 |
| `AdapterContext`（`backend/app/adapters/base.py`） | 只写：`emit_message` / `emit_checkpoint`；只读：`thread_messages`（L1）、`memory`（search/store，含 pgvector） | 文档 chunk 已可经 `memory.search` 与自动 recall 消费；控制台 inspector 仍缺                         |
| `POST /v1/runs`                                    | 可带可选 `thread_id` 绑定会话                                           | 无语义记忆；连续对话靠 Thread L1                                                                    |
| 控制台 Messages / Threads                          | Run 级 Messages + Thread 连续对话页 + 审批页                           | 注入审计已有 `Message.extra.memory_hit_ids`，但**无 Memory inspector 页面**浏览 / 搜索 / pin / forget |

L0 瘦身已落地：`memory.window_tokens` / `memory.summarize` 在 `_invoke_model` 前做 bounded context assembly；checkpoint 只存图控制态，恢复时从 `messages` 表重建窗口；`Run.metadata._resume` 只带 `checkpoint_index`，worker 从 DB hydrate（Java `ResumeMetadata` 同构）。在其之上，L1 `thread_messages`、L2 `episode_service` 的情景摘要与 `memory_hit_ids` 注入审计、L3 `memory_items.embedding` 的 pgvector 检索、`memory.search` / `memory.store` 工具与 `/v1/memories` API 也都已落地；没有的是文档切分 ingest 与 M3 治理。

设计原则（与 Phase 5 一致）：**记忆是 runtime 能力，adapter 只消费 API。** 不要用 LangGraph `MemorySaver` / AutoGen 内部 store 充当产品记忆，否则换 adapter 就丢记忆。

### 分层模型

```
L0  Working     当前 Run 的 Message + Checkpoint（已有，膨胀已治）
L1  Thread      同一 thread 下跨 Run 的短对话窗口（✅ M1）
L2  Episodic    Run 结束后的情景摘要，按时间回忆「上次做了什么」（✅ PR #112）
L3  Semantic    用户偏好、实体事实、文档切片；向量检索（✅ pgvector + memory.* 工具 + 文档切分 ingest；治理待做）
L4  Procedural  成功工具轨迹 / 可复用计划（后置，可选，未做）
```

L0 属于执行与审计；L1–L3 才是「Agent Memory」。L0 不能删，但必须停止把 L0 当长期记忆用。

作用域一律带 `tenant_id`，并支持 `project_id` / `agent_id` / `thread_id` / 可选 `user_id`。跨租户召回视为漏洞。

---

### 优化：先治现有 Working Memory（L0）

按投入产出比，这些在记忆服务上线前单独完成，降低了后续迁移成本。**L0 全部 9 项已落地**；`backend/tests/test_l0_memory_slimming.py` 把 checkpoint 解耦、保留策略与 resume payload 瘦身串成端到端回归，防止后续改动把大 blob 重新塞回 `Checkpoint.state` 或 `Run.metadata`。

1. ~~**Checkpoint 与 Message 解耦。**~~ 已落地：`_checkpoint_payload` 只写图控制态（`input`、`reply`、`tool_results`、`completed_nodes`、`pending_human`、`human_input`、`route`），**不**再拷贝 `messages`；`_initial_graph_state` 从 `thread_messages` / `run_messages` 重建窗口（旧 checkpoint 内联 messages 仍兼容）。入口：`langgraph_adapter.py`。
2. ~~**Checkpoint 保留策略。**~~ 已落地：`_prune_checkpoints` 只保留 latest + `pending_human` 人工审批点 + `retain` 标记的失败前一拍；`_retain_latest_checkpoint` 在 `step.failed` 时打标。入口：`run_service.py` `_handle_event("checkpoint.created")`。
3. ~~**Retry payload 瘦身。**~~ 已落地：`resume_metadata` 只写 `mode` / `checkpoint_index` / `human_input`；`parse_resume_context` 忽略历史内联 `checkpoint_state`；worker 用 `_hydrate_resume_checkpoint` 从 `checkpoints` 表读 `Checkpoint.state`。Python 与 Java（`ResumeMetadata`）两侧一致。入口：`resume_context.py`、`worker/executor.py`。
4. ~~**LLM 上下文窗口。**~~ `memory.window_tokens` / `memory.summarize`：`_invoke_model` 与 Thread seed 前做 bounded context assembly（pin system、尾部贪心保留、dropped compaction、tool-call chain repair）。
5. ~~**Message 分页与投影。**~~ 已落地：`GET /v1/runs/{id}/messages?cursor=&limit=`（Python / Java 两侧）；`GET /v1/runs/{id}` 只带最近 K 条（`messages_truncated` 标记）；控制台 `MessagesPanel` 改为分页。契约见 `api-contract.md`。
6. ~~**减少重复 emit。**~~ 已落地：`_emit_llm_system_prompt` 按唯一 prompt 去重并从已持久化 transcript 恢复 dedupe 状态；重复的 system / user 标记 `extra.kind=prompt_echo` 供 UI 折叠。
7. ~~**`emit_message` 关联 `step_id`。**~~ 契约补 `step_index`，runtime 解析为 `step_id`；各 adapter 已传递；SSE/API `Message.step_id` 与控制台 Messages 面板对齐。
8. ~~**体积与保留指标。**~~ 已落地：`agentflow.memory.checkpoint_bytes` / `messages_per_run` / `prompt_tokens_from_history` 三个 OTel histogram + `maybe_alert_*` 阈值告警（run 终态清除）；Prometheus 规则见 `docker/prometheus/alerts.yml`。
9. ~~**租户级保留 / 擦除。**~~ `POST /v1/runs/{id}/erase`、`POST /v1/organization/erase`、`POST /v1/retention/purge` + worker TTL sweeper；与 RBAC `tenant_id` 对齐；`MemoryErasureHook` 预留未来 Memory 行。

---

### 新增：真正的记忆服务（L1–L3）

建议拆成三期，每一期都有独立 API 与验收，避免「记忆服务」变成无边界项目。

#### M1 — Thread 短记忆（跨 Run 对话） ✅

**目标：** 同一会话连续 `POST /v1/runs` 时，worker 能自动带上最近对话，而不是让客户端把历史塞进 `input`。

- [x] 数据：`threads`（`id`, `tenant_id`, `project_id`, `agent_id`, 可选 `user_id`, `title`）+ `Run.thread_id`（nullable FK）。
- [x] API：`POST /v1/threads`；`POST /v1/runs` 接受 `thread_id`；`GET /v1/threads/{id}/messages`（跨 Run 合并，按时间/index）。
- [x] Runtime：`AdapterContext` 增加只读 `thread_messages: list[Message]`（已按窗口裁剪）。LangGraph / PydanticAI / AutoGen 从这里 seed，不各自查库。
- [x] 控制台：按 thread 看连续对话；Run 详情显示所属 thread。
- **非目标：** 向量检索、自动抽事实。

**验收：** 两次 Run 共用 `thread_id`，第二次模型 prompt 含第一次的 user/assistant 回合；不同 `tenant_id` 的 thread 404；不传 `thread_id` 行为与今日一致。

#### M2 — Episodic 摘要 + Memory API

**目标：** Run 结束后异步生成情景摘要，供后续 Run 以「上次结论」形式注入，而不是把全文 transcript 永远塞进窗口。

- [x] 数据：`memory_items`（`app/models/memory.py`；`scope`∈{thread,agent,project,user}、`kind`∈{episode,fact,document_chunk,procedure}、`embedding`、`expires_at`、`metadata`）；Java 侧 `MemoryItemEntity`。
- [x] 写入：`run_service.py` 在 SUCCEEDED/FAILED 终态同事务调 `EpisodeService.ingest_run`（`episode_service.py`），失败 Run 也记 `kind=episode` 且 `metadata.outcome=failed`。**与原设计的差异**：没有独立 `memory.ingest` 队列，`_summarize` 目前是从 transcript 启发式抽取 + 裁剪，未接小模型摘要。
- [x] 读取：`worker/executor.py` 调 `EpisodeService.recall`，top-3 以 `role=system` 的 `render_episode_block` 注入，并在 `Message.extra` 留 `kind=memory` + `memory_hit_ids` 审计（`tests/test_episodes.py` 覆盖）。`AdapterContext.memory.search/store` 经 `RunMemoryPortal` 提供主动记忆。
- [x] API：`GET/POST /v1/memories`、`DELETE /v1/memories/{id}`（Python `api/v1/memories.py`、Java `MemoriesController`）。
- [x] 内置工具：`memory.search` / `memory.store`（走 `AdapterToolSurface`，与 MCP 工具同一套 `ToolCall` 行）。作用域 id 来自当前 Run，调用参数里的 tenant/thread id 会被忽略。
- [x] 向量：Postgres `pgvector`（`memory_items.embedding`、`app/db/vector.py`）；embedding 模型可配。无 API key 时检索退回词重叠 + 时间衰减（含 CJK 分词）。
- [x] **文档切分 ingest（M2 收尾，已完成）**：`POST/GET/DELETE /v1/memories/documents`（Python + Java 两侧）、`app/services/document_ingest.py` 的段落/句子贪心切分 + overlap + `pgvector` 向量化，`recall` 覆盖 `document_chunk` 并注入 `memory_hit_ids`；无向量行在语义排序开启时仍走词重叠召回；擦除复用 `EpisodeErasureHook`。契约见 [api-contract.md](api-contract.md)，测试见 `tests/test_document_ingest.py`。

**验收：** 新 Run 能召回「三天前该 thread 已批准方案 X」✅；注入的 memory id 可在 `Message.extra` 审计 ✅（专门的控制台 inspector 仍缺）；删除一条 fact 后下一次 search 不再命中 ✅；跨租户 search 为空 ✅；上传文档 → 切分 → 召回 → 删除整篇闭环 ✅（`tests/test_document_ingest.py`）。

#### M3 — Semantic 治理与 Procedural（可选，前三项均未做）

- [ ] 事实冲突：同一 `key`（如 `user.preferred_language`）新写入覆盖旧值并留 `superseded_by`；代码里目前无 `superseded_by` 字段。
- [ ] 记忆评测：回归套件增加「是否错误召回过期事实 / 是否漏召回」用例，挂到现有 `regression-executions`。
- [ ] Procedural：把成功的 tool 序列收成 `kind=procedure`，仅对同 agent + 相似 input 检索；默认关闭。当前 `procedure` 仅为允许写入的 kind。
- [x] 多模态附件：与 Phase 5 流式附件共用对象存储（`attachments` 表 + local FS；记忆层日后只存引用与 caption embedding）。

---

### 数据模型（M1–M2，已落地）

相对 [data-model.md](data-model.md) 的增量，不改现有 `Message` 语义（它仍是 Run transcript）。下列结构已实现于 `app/models/memory.py`、`app/models/thread.py` 与 `Run.thread_id`；`document_chunk` 复用同一张表但尚无写入管道：

```
Thread ||--o{ Run : contains
Thread ||--o{ MemoryItem : scoped
Agent  ||--o{ MemoryItem : scoped
MemoryItem }o--o| Run : source

Thread { id PK, tenant_id, project_id, agent_id, user_id, title }
Run    { ... existing ..., thread_id FK nullable }
MemoryItem {
  id PK, tenant_id, project_id, agent_id, thread_id, user_id,
  kind, content, embedding vector, source_run_id,
  metadata, expires_at
}
```

`Checkpoint` 继续只服务 resume；禁止把长期事实写进 `Checkpoint.state`。

### Adapter 契约增量

```python
@dataclass
class AdapterContext:
    # 现有字段...
    thread_id: str | None = None
    memory: MemoryPortal | None = None  # search / store / window（pgvector 已接）

class MemoryPortal:
    async def window(self) -> list[dict]  # L1 已裁剪
    async def search(self, query: str, *, limit: int = 8) -> list[MemoryHit]
    async def store(self, content: str, *, kind: str = "fact") -> str
```

Adapters **不得** import SQLAlchemy 查 `messages` / `memory_items`（与现有「只通过 `ctx.emit_*` 写状态」同一纪律）。官方 LangGraph / PydanticAI / AutoGen 只在 seed 时调用 `window()`；需要主动记忆的 agent 走 builtin `memory.*` 工具。

### 控制台

- [x] Thread 列表与 thread 内 Run 时间线（`frontend/app/threads/`）。
- [x] 人工审批页与审批审计（`frontend/app/approvals/`、`ApprovalAudit`）。
- [ ] **Memory inspector**：按 scope 浏览、搜索、手动 pin/forget；目前无 `/memories` 页面，注入的 `memory_hit_ids` 只能从 `Message.extra` 看到。
- [ ] Run 详情：标注「本步注入的 memory hits」（同上，随 Memory inspector 一起做）。
- [x] Messages 支持折叠 system / `prompt_echo`；`MessagesPanel` 分页。
- [ ] Checkpoint 面板显示字节数 / 大 blob 默认折叠（指标 `agentflow.memory.checkpoint_bytes` 已导出，UI 未接）。

### 明确不做（除非单独立项）

- 把 LangGraph `PostgresSaver` 当产品记忆。
- 在 adapter 内直接调 OpenAI Assistants Threads。
- 无租户过滤的全局向量库。
- 用 Redis 当长期记忆（只适合 L1 热窗口缓存）。
- 把 `Message.content` 改成多模态 JSON（Phase 5 已改用独立 `attachments` 表 + `Message.extra.kind=attachment`）。

### 建议实施顺序

1. ~~L0 优化 1–3（checkpoint 瘦身 + resume 不塞大 blob）~~ — 已完成；`test_l0_memory_slimming.py` 端到端回归。
2. ~~L0 优化 4–6（窗口、分页、去重 emit）~~ — 已完成；`memory_window.py`、消息分页 API、prompt_echo 折叠。
3. ~~**M1 Thread**~~ — 已完成：`threads` + `Run.thread_id`；`AdapterContext.thread_messages`；控制台 Threads。
4. ~~M2 主体~~ — 已完成：情景摘要、pgvector 语义检索、`memory.search` / `memory.store`、注入审计、`/v1/memories` API（PR #112 / #146 / #147 / #144）。
5. ~~**M2 收尾：文档切分 ingest**~~ — 已完成：`/v1/memories/documents`（Python + Java）、切分 / 向量化 / 召回 / 删除闭环、契约与端到端测试。
6. **控制台 Memory inspector** —— 当前第一优先：让文档/事实检索在控制台可浏览、可审计、可运维。
7. **服务账号 API Key 动态签发 / 轮换** —— Phase 4 唯一未打勾项，与 [oidc.md](oidc.md) 的「production clients 应迁移到短时效 OIDC token」配套。
8. M3 治理与评测 —— 与回归套件一起（优先级最低）。

---

## 建议下一步

**已全部完成（原清单 1–5，2026-12-17 复核）：**

1. ~~**SSE `Last-Event-ID` 重放**~~ — `backend/app/events/bus.py`、`backend/app/api/v1/events.py`、Java `EventStreamService`。
2. ~~**队列 OTel 指标**~~ — `agentflow.queue.*` / `agentflow.worker.*` 全量导出；`worker/monitor.py` 告警；Grafana 面板。
3. ~~**Step 时间线 + ToolCall 面板**~~ — `StepTimeline` 与 `frontend/components/` 下检查面板（Phase 2 已验收）。
4. ~~**人工审批 UI**~~ — `frontend/app/approvals/page.tsx` + `ApprovalPanel` / `ApprovalAudit`（PR #108）。
5. ~~**Agent Memory L0 瘦身**~~ — 9 项全落地，`test_l0_memory_slimming.py` 端到端回归。
6. ~~**OIDC 认证 / M2 情景摘要与语义检索 / 文档切分 ingest**~~ — 本轮补记，分别见 [oidc.md](oidc.md) 与 M2 章节。

**当前待做（按投入产出比）：**

1. **控制台 Memory inspector** — 按 scope 浏览 / 搜索 / pin / forget，并在 Run 详情展示 `memory_hit_ids`；`/v1/memories` 与 `/v1/memories/documents` 已就绪，可直接对接。
2. **服务账号 API Key 动态管理** — 签发 / 轮换 / 撤销 API 与审计，补齐 Phase 4 最后一格。
3. 队列背压、双向流式（WebSocket / WebTransport）、M3 治理与评测 —— 更后置，需单独立项。

## 从哪里入手

| 目标                | 入口                                                                                                                                                                                     |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 事件重放            | `backend/app/events/bus.py`、`backend/app/api/v1/events.py`                                                                                                                              |
| 修控制台            | `frontend/app/runs/`、`frontend/components/`                                                                                                                                             |
| 新 adapter          | `backend/app/adapters/` + `__init__.py` 注册；MCP 见 [architecture.md](architecture.md#mcp-tool-bridge)                                                                                  |
| 扩展 API            | 先改 [api-contract.md](api-contract.md)，再实现 Java API；涉及执行协议时同步 Python Worker                                                                                               |
| 队列可靠性          | `backend/app/worker/queue.py`、`backend/app/worker/monitor.py`                                                                                                                           |
| 可观测性            | `backend/app/core/telemetry.py`、Java `RedMetricsFilter`                                                                                                                                 |
| Working memory 瘦身（已完成） | `backend/app/adapters/langgraph_adapter.py`、`backend/app/runtime/resume_context.py`、`backend/tests/test_l0_memory_slimming.py` |
| Thread / 记忆（L1–L3 主体已完成） | `backend/app/services/episode_service.py`、`app/runtime/memory_portal.py`、`app/models/memory.py`；Java `MemoriesController` / `MemoryService`；控制台 `frontend/app/threads/` |
| 文档切分 ingest（已完成） | `backend/app/services/document_ingest.py`、`app/api/v1/memories.py`、Java `MemoryService.ingestDocument`；契约见 [api-contract.md](api-contract.md) 与 [data-model.md](data-model.md) |
| Memory inspector（待做） | `frontend/app/memories/`、`frontend/components/`；读 `/v1/memories` 与 `Message.extra.memory_hit_ids` |
| 认证 / 服务账号 Key（部分） | `backend-java/src/main/java/io/agentflow/api/security/`、[oidc.md](oidc.md)、`docs/api-contract.md` |
| Run 对比 / 回归     | Java `RunComparisonsController` / `RegressionExecutionsController`；控制台 `frontend/app/regression/`                                                                                    |
