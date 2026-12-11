"""Orchestrator adapter contract.

Adapters expose a single async `run` method. The runtime gives them an
`AdapterContext` that is the adapter's only writable surface: every state
change must go through `ctx.emit_*` so the database and event bus stay in
sync. Adapters must not import SQLAlchemy or hit the event bus directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from ulid import ULID

from app.models.run import RunStatus
from app.runtime.resume_context import RunResumeContext
from app.schemas.run import EventType

EmitCallback = Callable[[EventType, dict[str, Any]], Awaitable[None]]


def new_tool_call_id() -> str:
    """Stable id linking ``tool_call.started`` ↔ ``tool_call.completed``."""
    return str(ULID())


@dataclass
class MemoryHit:
    """One recalled memory row. ``id`` is what audit ``memory_hit_ids`` stores."""

    id: str
    content: str
    score: float = 0.0
    source_run_id: str | None = None
    kind: str = "episode"


class MemoryPortal(Protocol):
    """Run-scoped memory API. Adapters use this instead of querying storage.

    Scope ids (tenant, thread, agent, project, user) are bound by the runtime.
    ``search`` / ``store`` must not accept caller-supplied ids.
    """

    async def window(self) -> list[dict[str, Any]]:
        """L1 thread window already trimmed for this run."""

    async def search(
        self,
        query: str,
        *,
        limit: int = 8,
        scope: str | None = None,
        kind: str | None = None,
    ) -> list[MemoryHit]:
        """Rank memories visible to this run."""

    async def store(
        self,
        content: str,
        *,
        kind: str = "fact",
        scope: str | None = None,
    ) -> str:
        """Persist one memory and return its id."""


@dataclass
class AdapterContext:
    """Per-run state exposed to adapters.

    The orchestrator implementation should call `emit` to publish lifecycle
    events. The runtime service translates each event into database writes
    plus an SSE broadcast.
    """

    run_id: str
    agent_id: str
    agent_config: dict[str, Any]
    input: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)
    resume: RunResumeContext | None = None
    # Ordered chat history loaded from the messages table on retry / resume.
    run_messages: list[dict[str, Any]] | None = None
    # Prior turns from the same thread (window-trimmed); empty when no thread.
    thread_id: str | None = None
    thread_messages: list[dict[str, Any]] = field(default_factory=list)
    # Episodes recalled for this run (empty when none). Also seeded as a system turn.
    memory_hits: list[MemoryHit] = field(default_factory=list)
    # Bound search/store for builtin ``memory.*`` tools. None outside a live run.
    memory: MemoryPortal | None = None
    # Multimodal attachments bound to this run (metadata + storage_key); empty when none.
    attachments: list[Any] = field(default_factory=list)
    step_index_base: int = 0
    emit: EmitCallback = field(
        default=None  # type: ignore[assignment]
    )

    async def emit_step_started(self, *, index: int, node: str, **data: Any) -> None:
        await self.emit("step.started", {"index": index, "node": node, **data})

    async def emit_step_completed(
        self, *, index: int, node: str, output: dict[str, Any] | None = None, **data: Any
    ) -> None:
        await self.emit(
            "step.completed",
            {"index": index, "node": node, "output": output, **data},
        )

    async def emit_step_failed(
        self, *, index: int, node: str, error: str, **data: Any
    ) -> None:
        await self.emit(
            "step.failed", {"index": index, "node": node, "error": error, **data}
        )

    async def emit_step_updated(
        self,
        *,
        index: int,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost_usd: float | None = None,
        latency_ms: int | None = None,
        **data: Any,
    ) -> None:
        """Flush deferred step metrics (tokens, cost, latency) without completing the step."""
        payload: dict[str, Any] = {"index": index, **data}
        if tokens_in is not None:
            payload["tokens_in"] = tokens_in
        if tokens_out is not None:
            payload["tokens_out"] = tokens_out
        if cost_usd is not None:
            payload["cost_usd"] = cost_usd
        if latency_ms is not None:
            payload["latency_ms"] = latency_ms
        await self.emit("step.updated", payload)

    async def emit_token_delta(
        self,
        *,
        step_index: int,
        delta: str,
        role: str = "assistant",
        part: str = "text",
        **data: Any,
    ) -> None:
        """Stream an incremental token chunk to SSE subscribers (no DB write).

        ``part`` discriminates fine-grained streams: ``text`` (default) for the
        visible reply, ``reasoning`` for model thinking / chain-of-thought, and
        ``attachment`` for multimodal attachment announcements (payload may
        include an ``attachment`` object). Reasoning / attachment deltas stay
        ephemeral; persist finished blocks with ``emit_message``.
        """
        await self.emit(
            "token.delta",
            {
                "step_index": step_index,
                "delta": delta,
                "role": role,
                "part": part,
                **data,
            },
        )

    async def emit_message(
        self,
        *,
        role: str,
        content: str,
        name: str | None = None,
        tool_call_id: str | None = None,
        step_index: int | None = None,
        **extra: Any,
    ) -> None:
        payload: dict[str, Any] = {
            "role": role,
            "content": content,
            "name": name,
            "extra": extra,
        }
        if tool_call_id is not None:
            payload["tool_call_id"] = tool_call_id
        if step_index is not None:
            payload["step_index"] = step_index
        await self.emit("message.created", payload)

    async def emit_tool_call_started(
        self,
        *,
        step_index: int,
        name: str,
        arguments: dict[str, Any],
        call_id: str | None = None,
    ) -> str:
        """Emit ``tool_call.started`` and return the association ``call_id``.

        Pass the returned id (or the same ``call_id``) to
        ``emit_tool_call_completed`` so parallel / same-name tool calls are
        matched correctly. When omitted, a new ULID is generated.
        """
        cid = call_id or new_tool_call_id()
        await self.emit(
            "tool_call.started",
            {
                "step_index": step_index,
                "name": name,
                "arguments": arguments,
                "call_id": cid,
            },
        )
        return cid

    async def emit_tool_call_completed(
        self,
        *,
        step_index: int,
        name: str,
        call_id: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        latency_ms: int | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "step_index": step_index,
            "name": name,
            "result": result,
            "error": error,
        }
        if call_id is not None:
            payload["call_id"] = call_id
        if latency_ms is not None:
            payload["latency_ms"] = latency_ms
        await self.emit("tool_call.completed", payload)

    async def emit_log(self, message: str, **fields: Any) -> None:
        await self.emit(
            "log",
            {"message": message, "at": datetime.now(UTC).isoformat(), **fields},
        )

    async def emit_checkpoint(
        self,
        *,
        state: dict[str, Any],
        label: str | None = None,
        **data: Any,
    ) -> None:
        """Persist an adapter-defined snapshot for retry / resume."""
        await self.emit(
            "checkpoint.created",
            {"label": label, "state": state, **data},
        )


@dataclass
class AdapterResult:
    """Final result of an adapter `run`."""

    status: RunStatus
    output: dict[str, Any] | None = None
    error: str | None = None


class OrchestratorAdapter(ABC):
    """Implement this to plug a new multi-agent framework into Hivemind."""

    name: str = "base"

    @abstractmethod
    async def run(self, ctx: AdapterContext) -> AdapterResult:
        """Execute one run end-to-end.

        Adapters should:
        - emit lifecycle events (`step.started`, `step.completed`, ...) via
          `ctx.emit_*` helpers,
        - return an `AdapterResult` describing the terminal outcome,
        - surface errors as `AdapterResult(status=FAILED, error=...)` rather
          than letting exceptions escape (the runtime will still convert
          uncaught exceptions, but explicit returns produce nicer audit logs).
        """

    async def retry(self, ctx: AdapterContext) -> AdapterResult:
        """Re-execute after failure, usually from a checkpoint.

        Override when retry semantics differ from a fresh run. The default
        delegates to ``run``; read ``ctx.resume`` for checkpoint state.
        """
        return await self.run(ctx)

    async def resume(self, ctx: AdapterContext) -> AdapterResult:
        """Continue after ``waiting_human``.

        Override to merge ``ctx.resume.human_input`` into graph state. The
        default delegates to ``run``.
        """
        return await self.run(ctx)


_registry: dict[str, OrchestratorAdapter] = {}


def register_adapter(name: str, adapter: OrchestratorAdapter) -> None:
    """Bind `name` to `adapter`.

    The runtime resolves a run's adapter by name and then reads `adapter.name`
    back to dispatch it (`RunService.start_run`), so names and instances must
    map one-to-one. Both directions are rejected rather than silently aliased.
    """
    if name in _registry:
        raise ValueError(f"Adapter already registered: {name!r}")
    for registered_name, registered in _registry.items():
        if registered is adapter:
            raise ValueError(
                f"Adapter instance already registered as {registered_name!r}, "
                f"cannot also register as {name!r}"
            )
    adapter.name = name
    _registry[name] = adapter


def register_adapters(adapters: Iterable[tuple[str, OrchestratorAdapter]]) -> None:
    """Register a batch atomically: on any failure the registry is left unchanged."""
    snapshot = dict(_registry)
    try:
        for name, adapter in adapters:
            register_adapter(name, adapter)
    except Exception:
        _registry.clear()
        _registry.update(snapshot)
        raise


def get_adapter(name: str) -> OrchestratorAdapter:
    if name not in _registry:
        raise KeyError(f"Unknown orchestrator adapter: {name!r}")
    return _registry[name]


def list_adapters() -> list[str]:
    return sorted(_registry)
