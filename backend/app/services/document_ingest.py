"""Split documents into retrieval-ready ``document_chunk`` memory rows.

The pipeline is intentionally runtime-side: it writes to the same
``memory_items`` table, vector column and erasure hooks as episodes and facts,
so recall, tenant isolation and GDPR erasure stay on one path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from app.models.memory import MemoryItem
from app.services.episode_service import SCOPES, EpisodeService

DEFAULT_CHUNK_SIZE = 800
DEFAULT_OVERLAP = 100
MAX_CHUNK_SIZE = 4000
MAX_OVERLAP = 400
MAX_CONTENT_LENGTH = 200_000
MAX_CHUNKS = 200
_LIST_CANDIDATES = 4000

_PARAGRAPH = re.compile(r"\n\s*\n+")
_SENTENCE = re.compile(r"(?<=[。！？.!?；;])")  # noqa: RUF001 - CJK sentence boundaries


class DocumentRejected(Exception):
    """The ingest request is invalid."""


class DocumentNotFound(Exception):
    """No chunk belongs to this document in the caller's tenant."""


def split_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[str]:
    """Greedy paragraph/sentence packing with a character-level overlap.

    CJK text has no word boundaries, so lengths are counted in characters and
    hard windows are used only for a single segment longer than ``chunk_size``.
    """
    if not 1 <= chunk_size <= MAX_CHUNK_SIZE:
        raise DocumentRejected(f"chunk_size must be between 1 and {MAX_CHUNK_SIZE}")
    if not 0 <= overlap < chunk_size:
        raise DocumentRejected("overlap must be >= 0 and smaller than chunk_size")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    segments: list[str] = []
    for paragraph in _PARAGRAPH.split(normalized):
        flat = " ".join(line.strip() for line in paragraph.splitlines() if line.strip())
        if not flat:
            continue
        for sentence in _SENTENCE.split(flat):
            piece = sentence.strip()
            if not piece:
                continue
            while len(piece) > chunk_size:
                segments.append(piece[:chunk_size])
                piece = piece[chunk_size - overlap :] if overlap else piece[chunk_size:]
            if piece:
                segments.append(piece)

    chunks: list[str] = []
    current = ""
    for segment in segments:
        candidate = f"{current} {segment}".strip() if current else segment
        if len(candidate) <= chunk_size:
            current = candidate
            continue
        if current:
            chunks.append(current)
        tail = current[-overlap:] if overlap else ""
        current = f"{tail} {segment}".strip() if tail else segment
        # A segment can still exceed the budget when overlap pushes it over.
        while len(current) > chunk_size:
            chunks.append(current[:chunk_size])
            current = current[chunk_size - overlap :] if overlap else current[chunk_size:]
    if current:
        chunks.append(current)
    return chunks


def _resolve_scope(
    scope: str | None,
    *,
    agent_id: str | None,
    thread_id: str | None,
    project_id: str | None,
    user_id: str | None,
) -> str:
    resolved = scope or ("thread" if thread_id else "agent" if agent_id else "")
    if resolved not in SCOPES:
        raise DocumentRejected("scope is required (thread, agent, project, or user)")
    if resolved == "thread" and not thread_id:
        raise DocumentRejected("thread scope requires thread_id")
    if resolved == "agent" and not agent_id:
        raise DocumentRejected("agent scope requires agent_id")
    if resolved == "project" and not project_id:
        raise DocumentRejected("project scope requires project_id")
    if resolved == "user" and not user_id:
        raise DocumentRejected("user scope requires user_id")
    return resolved


@dataclass
class DocumentSummary:
    document_id: str
    filename: str
    scope: str
    chunk_count: int
    created_at: datetime | None


@dataclass
class DocumentIngestResult:
    document_id: str
    filename: str
    scope: str
    chunk_count: int
    item_ids: list[str] = field(default_factory=list)


class DocumentIngestService:
    def __init__(self, session: AsyncSession, *, embedder: Any | None = None) -> None:
        self.session = session
        self.episodes = EpisodeService(session, embedder=embedder)

    async def ingest(
        self,
        *,
        tenant_id: str,
        content: str,
        filename: str = "document.txt",
        scope: str | None = None,
        agent_id: str | None = None,
        thread_id: str | None = None,
        project_id: str | None = None,
        user_id: str | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_OVERLAP,
        expires_at: datetime | None = None,
    ) -> DocumentIngestResult:
        body = content.strip()
        if not body:
            raise DocumentRejected("content is empty")
        if len(body) > MAX_CONTENT_LENGTH:
            raise DocumentRejected(f"content must be at most {MAX_CONTENT_LENGTH} characters")
        resolved = _resolve_scope(
            scope,
            agent_id=agent_id,
            thread_id=thread_id,
            project_id=project_id,
            user_id=user_id,
        )
        chunks = split_text(body, chunk_size=chunk_size, overlap=overlap)
        if not chunks:
            raise DocumentRejected("content has no usable text")
        if len(chunks) > MAX_CHUNKS:
            raise DocumentRejected(f"document produces more than {MAX_CHUNKS} chunks")

        document_id = str(ULID())
        name = (filename or "document.txt").strip()[:255]
        items: list[MemoryItem] = []
        for index, chunk in enumerate(chunks):
            item = MemoryItem(
                tenant_id=tenant_id,
                project_id=project_id,
                agent_id=agent_id,
                thread_id=thread_id,
                user_id=user_id,
                scope=resolved,
                kind="document_chunk",
                content=chunk,
                embedding=await self.episodes._embed(chunk),
                source_run_id=None,
                metadata_={
                    "document_id": document_id,
                    "filename": name,
                    "chunk_index": index,
                    "chunk_count": len(chunks),
                    "source": "document_ingest",
                },
                expires_at=expires_at,
            )
            self.session.add(item)
            items.append(item)
        await self.session.commit()
        for item in items:
            await self.session.refresh(item)
        return DocumentIngestResult(
            document_id=document_id,
            filename=name,
            scope=resolved,
            chunk_count=len(items),
            item_ids=[item.id for item in items],
        )

    async def list_documents(self, *, tenant_id: str) -> list[DocumentSummary]:
        rows = await self._chunks(tenant_id)
        grouped: dict[str, DocumentSummary] = {}
        for row in rows:
            meta = dict(row.metadata_ or {})
            document_id = str(meta.get("document_id") or "")
            if not document_id:
                continue
            summary = grouped.get(document_id)
            if summary is None:
                grouped[document_id] = DocumentSummary(
                    document_id=document_id,
                    filename=str(meta.get("filename") or "document.txt"),
                    scope=row.scope,
                    chunk_count=1,
                    created_at=row.created_at,
                )
                continue
            summary.chunk_count += 1
            if row.created_at and (
                summary.created_at is None or row.created_at < summary.created_at
            ):
                summary.created_at = row.created_at
        return sorted(
            grouped.values(),
            key=lambda summary: summary.created_at or datetime.max,
            reverse=True,
        )

    async def delete_document(self, document_id: str, *, tenant_id: str) -> int:
        rows = [
            row
            for row in await self._chunks(tenant_id)
            if str((row.metadata_ or {}).get("document_id") or "") == document_id
        ]
        if not rows:
            raise DocumentNotFound(document_id)
        await self.session.execute(
            delete(MemoryItem).where(MemoryItem.id.in_([row.id for row in rows]))
        )
        await self.session.commit()
        return len(rows)

    async def _chunks(self, tenant_id: str) -> list[MemoryItem]:
        stmt = (
            select(MemoryItem)
            .where(
                MemoryItem.tenant_id == tenant_id,
                MemoryItem.kind == "document_chunk",
            )
            .order_by(MemoryItem.created_at.desc())
            .limit(_LIST_CANDIDATES)
        )
        return list((await self.session.scalars(stmt)).all())
