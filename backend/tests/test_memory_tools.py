"""Builtin memory.search / memory.store tools, scoped to the current run."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.adapters.adapter_tools import AdapterToolSurface
from app.adapters.base import AdapterContext
from app.adapters.tool_errors import RecoverableToolError
from app.adapters.tool_registry import get_tool


class _RecordingContext(AdapterContext):
    def __init__(self) -> None:
        super().__init__(
            run_id="01TEST",
            agent_id="01AGENT",
            agent_config={},
            input={},
            emit=self._emit,
        )
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.events.append((event_type, data))


def test_memory_tools_are_registered():
    search = get_tool("memory.search")
    store = get_tool("memory.store")
    assert search.needs_context is True
    assert store.needs_context is True
    assert "query" in search.parameters["properties"]
    assert "content" in store.parameters["properties"]


@pytest.mark.asyncio
async def test_memory_tools_require_a_run_portal():
    ctx = _RecordingContext()
    surface = await AdapterToolSurface.open({}, ["memory.search"])
    try:
        with pytest.raises(RecoverableToolError) as exc_info:
            await surface.execute(
                ctx,
                step_index=0,
                name="memory.search",
                arguments={"query": "anything"},
            )
        assert exc_info.value.code == "memory_unavailable"
        completed = [data for event, data in ctx.events if event == "tool_call.completed"]
        assert completed[0]["error"]
        assert completed[0]["name"] == "memory.search"
    finally:
        await surface.close()


async def _poll_until(client, run_id: str, statuses: set[str], *, attempts: int = 80):
    body: dict = {}
    for _ in range(attempts):
        detail = await client.get(f"/v1/runs/{run_id}")
        body = detail.json()
        if body["status"] in statuses:
            return body
        await asyncio.sleep(0.05)
    return body


@pytest.mark.asyncio
async def test_memory_tools_store_search_and_ignore_foreign_scope(client):
    from ulid import ULID

    from app.adapters import register_adapter
    from app.adapters.base import AdapterResult, OrchestratorAdapter
    from app.db.session import SessionLocal
    from app.models.run import RunStatus
    from app.services.episode_service import EpisodeService

    async with SessionLocal() as session:
        await EpisodeService(session).store(
            tenant_id="other-tenant",
            content="FOREIGN-MEMORY-77",
            kind="fact",
            scope="agent",
            agent_id="other-agent",
        )

    adapter_name = f"memory-tools-{ULID()}"

    class MemoryToolAdapter(OrchestratorAdapter):
        name = adapter_name

        async def run(self, ctx) -> AdapterResult:
            await ctx.emit_step_started(index=0, node="memory")
            surface = await AdapterToolSurface.open(
                {"tools": ["memory.search", "memory.store"]},
                ["memory.search", "memory.store"],
            )
            try:
                operation = ctx.input.get("op")
                if operation == "store":
                    stored = await surface.execute(
                        ctx,
                        step_index=0,
                        name="memory.store",
                        arguments={
                            "content": ctx.input["content"],
                            "kind": "fact",
                            "tenant_id": "other-tenant",
                            "thread_id": "forged-thread",
                        },
                    )
                    found = await surface.execute(
                        ctx,
                        step_index=0,
                        name="memory.search",
                        arguments={
                            "query": ctx.input["content"],
                            "thread_id": "forged-thread",
                        },
                    )
                    foreign = await surface.execute(
                        ctx,
                        step_index=0,
                        name="memory.search",
                        arguments={"query": "FOREIGN-MEMORY-77"},
                    )
                    output = {"stored": stored, "found": found, "foreign": foreign}
                else:
                    found = await surface.execute(
                        ctx,
                        step_index=0,
                        name="memory.search",
                        arguments={
                            "query": ctx.input["query"],
                            "kind": ctx.input.get("kind"),
                        },
                    )
                    output = {"found": found}
            finally:
                await surface.close()
            await ctx.emit_step_completed(index=0, node="memory", output=output)
            return AdapterResult(status=RunStatus.SUCCEEDED, output=output)

    register_adapter(adapter_name, MemoryToolAdapter())

    agent = await client.post(
        "/v1/agents",
        json={
            "name": "memory-tool-bot",
            "adapter": adapter_name,
            "config": {"tools": ["memory.search", "memory.store"]},
        },
    )
    assert agent.status_code == 201, agent.text
    agent_id = agent.json()["id"]
    thread = await client.post("/v1/threads", json={"agent_id": agent_id, "title": "notes"})
    assert thread.status_code == 201, thread.text
    thread_id = thread.json()["id"]

    run1 = await client.post(
        "/v1/runs",
        json={
            "agent_id": agent_id,
            "thread_id": thread_id,
            "input": {"op": "store", "content": "方案代号 BLUE-17"},
        },
    )
    assert run1.status_code == 202, run1.text
    run1_id = run1.json()["id"]
    body1 = await _poll_until(client, run1_id, {"succeeded", "failed"})
    assert body1["status"] == "succeeded", body1
    stored_id = body1["output"]["stored"]["id"]
    assert body1["output"]["found"]["hits"][0]["id"] == stored_id
    assert "BLUE-17" in body1["output"]["found"]["hits"][0]["content"]
    assert all(
        "FOREIGN-MEMORY-77" not in hit["content"]
        for hit in body1["output"]["foreign"]["hits"]
    )
    tool_names = [call["name"] for step in body1["steps"] for call in step["tool_calls"]]
    assert tool_names.count("memory.store") == 1
    assert tool_names.count("memory.search") == 2

    listed = await client.get("/v1/memories", params={"thread_id": thread_id, "q": "BLUE-17"})
    assert listed.status_code == 200, listed.text
    facts = [row for row in listed.json() if row["kind"] == "fact"]
    assert len(facts) == 1
    assert facts[0]["id"] == stored_id
    assert facts[0]["thread_id"] == thread_id
    assert facts[0]["tenant_id"] == "default"
    assert facts[0]["source_run_id"] == run1_id
    assert facts[0]["metadata"]["source"] == "memory.store"

    hidden = await client.get("/v1/memories", params={"q": "FOREIGN-MEMORY-77"})
    assert all("FOREIGN-MEMORY-77" not in row["content"] for row in hidden.json())

    run2 = await client.post(
        "/v1/runs",
        json={
            "agent_id": agent_id,
            "thread_id": thread_id,
            "input": {"op": "search", "query": "BLUE-17", "kind": "fact"},
        },
    )
    assert run2.status_code == 202, run2.text
    body2 = await _poll_until(client, run2.json()["id"], {"succeeded", "failed"})
    assert body2["status"] == "succeeded", body2
    assert body2["output"]["found"]["hits"][0]["id"] == stored_id
