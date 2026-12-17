"""Builtin ``memory.search`` and ``memory.store`` tools.

Agents opt in by listing these keys in ``agent.config.tools``. Calls go
through ``AdapterToolSurface``, so each one is a normal ``ToolCall`` row.

Identity is taken from ``ctx.memory``. Arguments named ``tenant_id``,
``thread_id``, ``agent_id``, ``project_id``, or ``user_id`` are ignored.
"""

from __future__ import annotations

from typing import Any

from app.adapters.base import AdapterContext
from app.adapters.tool_errors import RecoverableToolError
from app.adapters.tool_registry import register_tool

_SEARCH_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "What to recall. Empty returns the most recent matches.",
        },
        "scope": {
            "type": "string",
            "enum": ["thread", "agent", "project", "user"],
            "description": (
                "Whose memories to search. Defaults to this run's thread when "
                "it has one, otherwise this agent. Ids are taken from the run."
            ),
        },
        "kind": {
            "type": "string",
            "enum": ["episode", "fact", "document_chunk", "procedure"],
            "description": "Optional kind filter.",
        },
        "limit": {
            "type": "integer",
            "description": "Maximum hits, from 1 to 20. Defaults to 8.",
        },
    },
    "required": ["query"],
}

_STORE_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "content": {
            "type": "string",
            "description": "Fact or note to remember.",
        },
        "kind": {
            "type": "string",
            "enum": ["episode", "fact", "document_chunk", "procedure"],
            "description": "Defaults to fact.",
        },
        "scope": {
            "type": "string",
            "enum": ["thread", "agent", "project", "user"],
            "description": (
                "Where to store it. Defaults to this run's thread when it has "
                "one, otherwise this agent."
            ),
        },
    },
    "required": ["content"],
}


def _reject(exc: Exception) -> RecoverableToolError:
    return RecoverableToolError(
        code="memory_rejected",
        public_message=str(exc),
    )


def _optional_str(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _limit(arguments: dict[str, Any]) -> int:
    raw = arguments.get("limit")
    if raw is None or raw == "":
        return 8
    try:
        parsed = int(raw)
    except (TypeError, ValueError) as exc:
        raise RecoverableToolError(
            code="memory_rejected",
            public_message="limit must be an integer from 1 to 20",
        ) from exc
    if parsed < 1 or parsed > 20:
        raise RecoverableToolError(
            code="memory_rejected",
            public_message="limit must be an integer from 1 to 20",
        )
    return parsed


def _portal(ctx: AdapterContext):
    if ctx.memory is None:
        raise RecoverableToolError(
            code="memory_unavailable",
            public_message="Memory is not available for this run.",
        )
    return ctx.memory


async def memory_search(arguments: dict[str, Any], ctx: AdapterContext) -> dict[str, Any]:
    from app.services.episode_service import MemoryRejected

    portal = _portal(ctx)
    try:
        hits = await portal.search(
            str(arguments.get("query") or ""),
            limit=_limit(arguments),
            scope=_optional_str(arguments, "scope"),
            kind=_optional_str(arguments, "kind"),
        )
    except MemoryRejected as exc:
        raise _reject(exc) from exc
    return {
        "hits": [
            {
                "id": hit.id,
                "content": hit.content,
                "score": hit.score,
                "kind": hit.kind,
                "source_run_id": hit.source_run_id,
            }
            for hit in hits
        ]
    }


async def memory_store(arguments: dict[str, Any], ctx: AdapterContext) -> dict[str, Any]:
    from app.services.episode_service import MemoryRejected

    portal = _portal(ctx)
    kind = _optional_str(arguments, "kind") or "fact"
    try:
        memory_id = await portal.store(
            str(arguments.get("content") or ""),
            kind=kind,
            scope=_optional_str(arguments, "scope"),
        )
    except MemoryRejected as exc:
        raise _reject(exc) from exc
    return {"id": memory_id, "kind": kind}


def register_memory_tools() -> None:
    register_tool(
        "memory.search",
        memory_search,
        description=(
            "Recall memories for this run. Uses cosine similarity when embeddings "
            "are configured, otherwise token overlap. Defaults to the current "
            "thread. Does not accept tenant or thread ids; those come from the run."
        ),
        parameters=_SEARCH_PARAMETERS,
        needs_context=True,
        overwrite=True,
    )
    register_tool(
        "memory.store",
        memory_store,
        description=(
            "Remember a fact for this run's thread (or agent, when there is "
            "no thread). Does not accept tenant or thread ids."
        ),
        parameters=_STORE_PARAMETERS,
        needs_context=True,
        overwrite=True,
    )
