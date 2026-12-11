"""Semantic memory ranking and the OpenAI-compatible embedding client."""

from __future__ import annotations

import json

import httpx
import pytest

from app.db.vector import format_vector_literal
from app.runtime.embeddings import EmbeddingError, OpenAIEmbedder, cosine_similarity


class _MappedEmbedder:
    def __init__(self, mapping: dict[str, list[float]], default: list[float]) -> None:
        self.mapping = mapping
        self.default = default
        self.calls: list[str] = []

    async def embed(self, text: str) -> list[float]:
        self.calls.append(text)
        for needle, vector in self.mapping.items():
            if needle in text:
                return vector
        return list(self.default)


def test_cosine_similarity_is_one_for_the_same_direction():
    assert cosine_similarity([1.0, 0.0], [2.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0], [1.0, 0.0]) == 0.0


def test_format_vector_literal_rejects_non_finite_values():
    assert format_vector_literal([0.5, -1]) == "[0.50000000,-1.00000000]"
    with pytest.raises(ValueError):
        format_vector_literal([float("nan")])


@pytest.mark.asyncio
async def test_openai_embedder_posts_model_and_dimensions():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.25, 0.75]}]},
        )

    embedder = OpenAIEmbedder(
        api_key="test-key",
        base_url="https://example.test/v1",
        model="text-embedding-3-small",
        dimensions=2,
        transport=httpx.MockTransport(handler),
    )
    vector = await embedder.embed("remember the plan")
    assert vector == [0.25, 0.75]
    assert seen["url"] == "https://example.test/v1/embeddings"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["model"] == "text-embedding-3-small"
    assert seen["body"]["dimensions"] == 2
    assert seen["body"]["input"] == "remember the plan"


@pytest.mark.asyncio
async def test_openai_embedder_rejects_wrong_width():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})

    embedder = OpenAIEmbedder(
        api_key="test-key",
        base_url="https://example.test/v1",
        model="text-embedding-3-small",
        dimensions=2,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(EmbeddingError):
        await embedder.embed("nope")


@pytest.mark.asyncio
async def test_search_ranks_by_embedding_without_token_overlap(client):
    from app.db.session import SessionLocal
    from app.services.episode_service import EpisodeService

    embedder = _MappedEmbedder(
        {"weather": [0.0, 1.0]},
        [1.0, 0.0],
    )
    async with SessionLocal() as session:
        service = EpisodeService(session, embedder=embedder)
        weather = await service.store(
            tenant_id="default",
            content="weather today",
            kind="fact",
            scope="agent",
            agent_id="agent-embed",
        )
        code = await service.store(
            tenant_id="default",
            content="BLUE-17",
            kind="fact",
            scope="agent",
            agent_id="agent-embed",
        )
        other = await service.store(
            tenant_id="other-tenant",
            content="BLUE-17",
            kind="fact",
            scope="agent",
            agent_id="agent-embed",
        )
        ranked = await service.search(
            tenant_id="default",
            query="what was the secret code",
            agent_id="agent-embed",
            kind="fact",
            limit=5,
        )

    assert ranked[0][0].id == code.id
    assert ranked[0][1] == pytest.approx(1.0)
    assert all(item.id != weather.id or score < 0.2 for item, score in ranked)
    assert all(item.id != other.id for item, _score in ranked)
    assert code.embedding == [1.0, 0.0]
    assert "what was the secret code" in embedder.calls


@pytest.mark.asyncio
async def test_store_keeps_the_row_when_embedding_fails(client):
    from app.db.session import SessionLocal
    from app.services.episode_service import EpisodeService

    class _Broken:
        async def embed(self, _text: str) -> list[float]:
            raise EmbeddingError("provider down")

    async with SessionLocal() as session:
        service = EpisodeService(session, embedder=_Broken())
        item = await service.store(
            tenant_id="default",
            content="still saved",
            kind="fact",
            scope="agent",
            agent_id="agent-embed",
        )
        assert item.embedding is None
        ranked = await service.search(
            tenant_id="default",
            query="still saved",
            agent_id="agent-embed",
            kind="fact",
        )
    assert ranked[0][0].id == item.id
