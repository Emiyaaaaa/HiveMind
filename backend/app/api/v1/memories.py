"""List, write, and forget memory items. Episodes are written by the worker."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthPrincipal, Role, require_role
from app.db.session import get_session
from app.schemas.document import DocumentIngest, DocumentIngestRead, DocumentRead
from app.schemas.memory import MemoryCreate, MemoryRead, memory_read
from app.services.document_ingest import (
    DocumentIngestService,
    DocumentNotFound,
    DocumentRejected,
)
from app.services.episode_service import EpisodeService, MemoryNotFound, MemoryRejected

router = APIRouter(prefix="/memories", tags=["memories"])


def get_episode_service(session: AsyncSession = Depends(get_session)) -> EpisodeService:
    return EpisodeService(session)


def get_document_service(
    session: AsyncSession = Depends(get_session),
) -> DocumentIngestService:
    return DocumentIngestService(session)


@router.get("", response_model=list[MemoryRead])
async def search_memories(
    q: str = "",
    scope: str | None = None,
    kind: str | None = None,
    thread_id: str | None = None,
    agent_id: str | None = None,
    limit: int = 20,
    service: EpisodeService = Depends(get_episode_service),
    principal: AuthPrincipal = Depends(require_role(Role.VIEWER)),
) -> list[MemoryRead]:
    rows = await service.search(
        tenant_id=principal.tenant_id,
        query=q,
        scope=scope,
        kind=kind,
        thread_id=thread_id,
        agent_id=principal.agent_id or agent_id,
        project_id=principal.project_id,
        limit=limit,
    )
    return [memory_read(item, score) for item, score in rows]


@router.post("", response_model=MemoryRead, status_code=status.HTTP_201_CREATED)
async def create_memory(
    payload: MemoryCreate,
    service: EpisodeService = Depends(get_episode_service),
    principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> MemoryRead:
    if principal.agent_id and payload.agent_id and payload.agent_id != principal.agent_id:
        raise HTTPException(status_code=404, detail="Memory not found")
    try:
        item = await service.store(
            tenant_id=principal.tenant_id,
            content=payload.content,
            kind=payload.kind,
            scope=payload.scope,
            agent_id=principal.agent_id or payload.agent_id,
            thread_id=payload.thread_id,
            project_id=principal.project_id or payload.project_id,
            user_id=payload.user_id,
            expires_at=payload.expires_at,
            metadata=payload.metadata,
        )
    except MemoryRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return memory_read(item)


@router.post("/documents", response_model=DocumentIngestRead, status_code=status.HTTP_201_CREATED)
async def ingest_document(
    payload: DocumentIngest,
    service: DocumentIngestService = Depends(get_document_service),
    principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> DocumentIngestRead:
    if principal.agent_id and payload.agent_id and payload.agent_id != principal.agent_id:
        raise HTTPException(status_code=404, detail="Memory not found")
    try:
        result = await service.ingest(
            tenant_id=principal.tenant_id,
            content=payload.content,
            filename=payload.filename,
            scope=payload.scope,
            agent_id=principal.agent_id or payload.agent_id,
            thread_id=payload.thread_id,
            project_id=principal.project_id or payload.project_id,
            user_id=payload.user_id,
            chunk_size=payload.chunk_size,
            overlap=payload.overlap,
            expires_at=payload.expires_at,
        )
    except DocumentRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DocumentIngestRead(
        document_id=result.document_id,
        filename=result.filename,
        scope=result.scope,
        chunk_count=result.chunk_count,
        item_ids=result.item_ids,
    )


@router.get("/documents", response_model=list[DocumentRead])
async def list_documents(
    service: DocumentIngestService = Depends(get_document_service),
    principal: AuthPrincipal = Depends(require_role(Role.VIEWER)),
) -> list[DocumentRead]:
    rows = await service.list_documents(tenant_id=principal.tenant_id)
    return [
        DocumentRead(
            document_id=row.document_id,
            filename=row.filename,
            scope=row.scope,
            chunk_count=row.chunk_count,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: str,
    service: DocumentIngestService = Depends(get_document_service),
    principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> None:
    try:
        await service.delete_document(document_id, tenant_id=principal.tenant_id)
    except DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail=f"Document not found: {exc}") from exc


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(
    memory_id: str,
    service: EpisodeService = Depends(get_episode_service),
    principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> None:
    try:
        await service.delete(
            memory_id,
            tenant_id=principal.tenant_id,
            project_id=principal.project_id,
            agent_id=principal.agent_id,
        )
    except MemoryNotFound as exc:
        raise HTTPException(status_code=404, detail=f"Memory not found: {exc}") from exc
