"""Document chunk ingest: split, store, recall, isolate, and forget."""

from __future__ import annotations

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.services.document_ingest import split_text


def test_split_text_packs_paragraphs_with_overlap():
    text = "第一段讲部署流程,包含 ROLLBACK-77。\n\n第二段讲监控告警。\n\n第三段讲容量规划。"
    chunks = split_text(text, chunk_size=24, overlap=6)
    assert chunks
    assert all(len(chunk) <= 24 for chunk in chunks)
    assert "ROLLBACK-77" in "".join(chunks)
    assert "监控告警" in "".join(chunks)
    assert chunks[0].startswith("第一段")


def test_split_text_handles_empty_and_invalid_settings():
    assert split_text("  \n\n ") == []
    assert split_text("x" * 30, chunk_size=10, overlap=0) == ["x" * 10] * 3

    from app.services.document_ingest import DocumentRejected

    with pytest.raises(DocumentRejected):
        split_text("hello", chunk_size=0)
    with pytest.raises(DocumentRejected):
        split_text("hello", chunk_size=10, overlap=10)


@pytest.mark.asyncio
async def test_document_lifecycle_through_api(client):
    body = "部署手册:回滚代号 ROLLBACK-77。\n\n" * 8
    created = await client.post(
        "/v1/memories/documents",
        json={
            "content": body,
            "filename": "runbook.txt",
            "scope": "agent",
            "agent_id": "01DOCAGENT",
            "chunk_size": 120,
            "overlap": 20,
        },
    )
    assert created.status_code == 201, created.text
    result = created.json()
    assert result["filename"] == "runbook.txt"
    assert result["scope"] == "agent"
    assert result["chunk_count"] > 1
    assert len(result["item_ids"]) == result["chunk_count"]

    listed = await client.get("/v1/memories/documents")
    assert listed.status_code == 200
    docs = listed.json()
    assert len(docs) == 1
    assert docs[0]["document_id"] == result["document_id"]
    assert docs[0]["chunk_count"] == result["chunk_count"]

    chunks = await client.get(
        "/v1/memories", params={"kind": "document_chunk", "agent_id": "01DOCAGENT"}
    )
    assert chunks.status_code == 200
    assert {row["id"] for row in chunks.json()} == set(result["item_ids"])
    assert all(row["metadata"]["document_id"] == result["document_id"] for row in chunks.json())
    assert all(row["metadata"]["source"] == "document_ingest" for row in chunks.json())
    assert all(row["kind"] == "document_chunk" for row in chunks.json())

    hits = await client.get(
        "/v1/memories", params={"q": "ROLLBACK-77", "kind": "document_chunk"}
    )
    assert hits.status_code == 200
    assert hits.json()

    deleted = await client.delete(f"/v1/memories/documents/{result['document_id']}")
    assert deleted.status_code == 204
    assert (await client.get("/v1/memories/documents")).json() == []
    assert (
        await client.get("/v1/memories", params={"kind": "document_chunk"})
    ).json() == []
    assert (
        await client.delete(f"/v1/memories/documents/{result['document_id']}")
    ).status_code == 404


@pytest.mark.asyncio
async def test_document_ingest_validates_scope_and_content(client):
    bad = await client.post(
        "/v1/memories/documents",
        json={"content": "no scope", "scope": "thread"},
    )
    assert bad.status_code == 422
    too_many = await client.post(
        "/v1/memories/documents",
        json={"content": "x" * 100, "scope": "agent", "agent_id": "A", "chunk_size": 2, "overlap": 1},
    )
    assert too_many.status_code == 422


@pytest.mark.asyncio
async def test_document_chunks_are_recalled_into_the_next_run(client):
    from ulid import ULID

    from app.adapters import register_adapter
    from app.adapters.base import AdapterContext, AdapterResult, OrchestratorAdapter
    from app.models.run import RunStatus

    captured: list[dict] = []
    adapter_name = f"document-capture-{ULID()}"

    class CaptureAdapter(OrchestratorAdapter):
        name = adapter_name

        async def run(self, ctx: AdapterContext) -> AdapterResult:
            captured.append(
                {
                    "thread": list(ctx.thread_messages),
                    "hits": [hit.id for hit in ctx.memory_hits],
                }
            )
            await ctx.emit_step_started(index=0, node="reply")
            await ctx.emit_message(role="user", content="回滚怎么做", step_index=0)
            await ctx.emit_step_completed(index=0, node="reply", output={})
            return AdapterResult(status=RunStatus.SUCCEEDED, output={})

    register_adapter(adapter_name, CaptureAdapter())
    agent = await client.post(
        "/v1/agents", json={"name": "runbook-bot", "adapter": adapter_name, "config": {}}
    )
    assert agent.status_code == 201, agent.text
    agent_id = agent.json()["id"]

    ingested = await client.post(
        "/v1/memories/documents",
        json={
            "content": "回滚手册:执行 ROLLBACK-77 后重启网关。\n\n监控手册:观察 P95 延迟。",
            "filename": "runbook.txt",
            "scope": "agent",
            "agent_id": agent_id,
            "chunk_size": 100,
            "overlap": 20,
        },
    )
    assert ingested.status_code == 201, ingested.text

    run = await client.post(
        "/v1/runs", json={"agent_id": agent_id, "input": {"prompt": "回滚怎么做"}}
    )
    assert run.status_code == 202, run.text
    for _ in range(80):
        detail = await client.get(f"/v1/runs/{run.json()['id']}")
        if detail.json()["status"] in {"succeeded", "failed"}:
            break
        await asyncio.sleep(0.05)
    assert detail.json()["status"] == "succeeded"

    assert captured and captured[0]["hits"]
    seeded = captured[0]["thread"][0]
    assert seeded["role"] == "system"
    assert "ROLLBACK-77" in seeded["content"]

    messages = await client.get(f"/v1/runs/{run.json()['id']}/messages")
    audit = [m for m in messages.json()["items"] if m["extra"].get("kind") == "memory"]
    assert audit
    assert audit[0]["extra"]["memory_hit_ids"] == captured[0]["hits"]


@pytest.mark.asyncio
async def test_document_ingest_is_tenant_scoped(monkeypatch):
    monkeypatch.setenv("AGENTFLOW_AUTH_ENABLED", "true")
    monkeypatch.setenv(
        "AGENTFLOW_AUTH_API_KEYS", "admin-a:tenant-a:admin,admin-b:tenant-b:admin"
    )
    from app.core.config import get_settings
    from app.main import app

    get_settings.cache_clear()
    headers_a = {"Authorization": "Bearer admin-a"}
    headers_b = {"Authorization": "Bearer admin-b"}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        async with app.router.lifespan_context(app):
            created = await ac.post(
                "/v1/memories/documents",
                headers=headers_a,
                json={
                    "content": "tenant A secret ALPHA-1",
                    "scope": "agent",
                    "agent_id": "A",
                },
            )
            assert created.status_code == 201, created.text
            document_id = created.json()["document_id"]
            assert (await ac.get("/v1/memories/documents", headers=headers_b)).json() == []
            assert (
                await ac.get("/v1/memories", headers=headers_b, params={"kind": "document_chunk"})
            ).json() == []
            assert (
                await ac.delete(
                    f"/v1/memories/documents/{document_id}", headers=headers_b
                )
            ).status_code == 404
            assert (await ac.get("/v1/memories/documents", headers=headers_a)).json()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_unembedded_chunks_stay_visible_with_semantic_ranking(client):
    """A chunk written without a vector is still returned when an embedder exists."""
    from app.db.session import SessionLocal
    from app.models.memory import MemoryItem
    from app.services.episode_service import EpisodeService

    class _MappedEmbedder:
        async def embed(self, _text: str) -> list[float]:
            return [1.0, 0.0]

    async with SessionLocal() as session:
        embedded = await EpisodeService(session, embedder=_MappedEmbedder()).store(
            tenant_id="default",
            content="embedded fact",
            kind="fact",
            scope="agent",
            agent_id="agent-mixed",
        )
        session.add(
            MemoryItem(
                tenant_id="default",
                scope="agent",
                agent_id="agent-mixed",
                kind="document_chunk",
                content="UNVECTORED-42",
                metadata_={"document_id": "doc-1", "source": "document_ingest"},
            )
        )
        await session.commit()
        ranked = await EpisodeService(session, embedder=_MappedEmbedder()).search(
            tenant_id="default",
            query="UNVECTORED-42",
            agent_id="agent-mixed",
            limit=5,
        )

    ids = {item.id for item, _ in ranked}
    assert embedded.id in ids
    assert any(item.content == "UNVECTORED-42" for item, _ in ranked)
