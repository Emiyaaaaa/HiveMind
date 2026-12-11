"""Configurable text embeddings for memory search.

The default client calls an OpenAI-compatible ``/embeddings`` endpoint.
When no API key is configured, memory search stays on token overlap.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from app.core.config import get_settings


class EmbeddingError(Exception):
    """The embedding provider rejected the request or returned a bad vector."""


class TextEmbedder(Protocol):
    async def embed(self, text: str) -> list[float]:
        """Return one embedding for ``text``."""


class OpenAIEmbedder:
    """POST ``{base_url}/embeddings`` and check the configured width."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dimensions: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimensions = dimensions
        self._transport = transport

    async def embed(self, text: str) -> list[float]:
        payload: dict[str, object] = {"model": self.model, "input": text}
        if self.dimensions > 0:
            payload["dimensions"] = self.dimensions
        async with httpx.AsyncClient(transport=self._transport, timeout=30.0) as client:
            response = await client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
        if response.status_code >= 400:
            raise EmbeddingError(f"embedding request failed: {response.status_code}")
        try:
            rows = response.json()["data"]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError("embedding response is missing data") from exc
        if not isinstance(rows, list) or not rows:
            raise EmbeddingError("embedding response is missing data")
        rows = sorted(rows, key=lambda row: int(row.get("index", 0)))
        vector = rows[0].get("embedding")
        if not isinstance(vector, list):
            raise EmbeddingError("embedding response is missing data")
        if self.dimensions > 0 and len(vector) != self.dimensions:
            raise EmbeddingError(
                f"expected {self.dimensions} dimensions, got {len(vector)}"
            )
        return [float(item) for item in vector]


def get_embedder() -> TextEmbedder | None:
    """Shared embedder, or None when semantic search is off."""
    settings = get_settings()
    if not settings.memory_embedding_enabled or not settings.openai_api_key:
        return None
    return OpenAIEmbedder(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.memory_embedding_model,
        dimensions=settings.memory_embedding_dimensions,
    )


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine similarity in ``[-1, 1]``. Mismatched or empty vectors score 0."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / ((left_norm ** 0.5) * (right_norm ** 0.5))
