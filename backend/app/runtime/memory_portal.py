"""Run-scoped memory portal. Builtin tools call this; adapters do not.

Scope identifiers come from the run that owns the portal. Tool arguments
cannot point a search or a write at another tenant, thread, agent, project,
or user.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.base import MemoryHit
from app.services.episode_service import KINDS, SCOPES, EpisodeService, MemoryRejected

_DEFAULT_LIMIT = 8
_MAX_LIMIT = 20


class RunMemoryPortal:
    """``MemoryPortal`` bound to one run."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        tenant_id: str,
        run_id: str,
        agent_id: str | None,
        thread_id: str | None,
        project_id: str | None,
        user_id: str | None,
        thread_messages: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self.tenant_id = tenant_id
        self.run_id = run_id
        self.agent_id = agent_id
        self.thread_id = thread_id
        self.project_id = project_id
        self.user_id = user_id
        self._thread_messages = list(thread_messages or [])

    async def window(self) -> list[dict[str, Any]]:
        return list(self._thread_messages)

    async def search(
        self,
        query: str,
        *,
        limit: int = _DEFAULT_LIMIT,
        scope: str | None = None,
        kind: str | None = None,
    ) -> list[MemoryHit]:
        if kind is not None and kind not in KINDS:
            raise MemoryRejected(f"kind must be one of {sorted(KINDS)}")
        filters = self._filters(scope)
        bounded = max(1, min(int(limit), _MAX_LIMIT))
        async with self._session_factory() as session:
            rows = await EpisodeService(session).search(
                tenant_id=self.tenant_id,
                query=query,
                kind=kind,
                limit=bounded,
                **filters,
            )
        return [
            MemoryHit(
                id=item.id,
                content=item.content,
                score=score,
                source_run_id=item.source_run_id,
                kind=item.kind,
            )
            for item, score in rows
        ]

    async def store(
        self,
        content: str,
        *,
        kind: str = "fact",
        scope: str | None = None,
    ) -> str:
        if kind not in KINDS:
            raise MemoryRejected(f"kind must be one of {sorted(KINDS)}")
        resolved = scope or ("thread" if self.thread_id else "agent")
        ids = self._ids(resolved)
        async with self._session_factory() as session:
            item = await EpisodeService(session).store(
                tenant_id=self.tenant_id,
                content=content,
                kind=kind,
                scope=resolved,
                source_run_id=self.run_id,
                metadata={"source": "memory.store"},
                **ids,
            )
        return item.id

    def _filters(self, scope: str | None) -> dict[str, str]:
        if scope is None:
            if self.thread_id:
                return {"thread_id": self.thread_id}
            if self.agent_id:
                return {"agent_id": self.agent_id}
            return {}
        self._ids(scope)
        if scope == "thread":
            assert self.thread_id is not None
            return {"scope": "thread", "thread_id": self.thread_id}
        if scope == "agent":
            assert self.agent_id is not None
            return {"scope": "agent", "agent_id": self.agent_id}
        if scope == "project":
            assert self.project_id is not None
            return {"scope": "project", "project_id": self.project_id}
        assert self.user_id is not None
        return {"scope": "user", "user_id": self.user_id}

    def _ids(self, scope: str) -> dict[str, str]:
        if scope not in SCOPES:
            raise MemoryRejected("scope must be one of thread, agent, project, user")
        if scope == "thread":
            if not self.thread_id:
                raise MemoryRejected("thread scope requires a thread")
            ids: dict[str, str] = {"thread_id": self.thread_id}
            if self.agent_id:
                ids["agent_id"] = self.agent_id
            if self.project_id:
                ids["project_id"] = self.project_id
            return ids
        if scope == "agent":
            if not self.agent_id:
                raise MemoryRejected("agent scope requires an agent")
            ids = {"agent_id": self.agent_id}
            if self.project_id:
                ids["project_id"] = self.project_id
            return ids
        if scope == "project":
            if not self.project_id:
                raise MemoryRejected("project scope requires a project")
            ids = {"project_id": self.project_id}
            if self.agent_id:
                ids["agent_id"] = self.agent_id
            return ids
        if not self.user_id:
            raise MemoryRejected("user scope requires a user")
        ids = {"user_id": self.user_id}
        if self.agent_id:
            ids["agent_id"] = self.agent_id
        return ids
