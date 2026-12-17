"""Document ingest request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.services.document_ingest import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_OVERLAP,
    MAX_CONTENT_LENGTH,
)


class DocumentIngest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)
    filename: str = Field(default="document.txt", max_length=255)
    scope: str | None = None
    agent_id: str | None = None
    thread_id: str | None = None
    project_id: str | None = None
    user_id: str | None = None
    chunk_size: int = DEFAULT_CHUNK_SIZE
    overlap: int = DEFAULT_OVERLAP
    expires_at: datetime | None = None


class DocumentRead(BaseModel):
    document_id: str
    filename: str
    scope: str
    chunk_count: int
    created_at: datetime | None = None


class DocumentIngestRead(BaseModel):
    document_id: str
    filename: str
    scope: str
    chunk_count: int
    item_ids: list[str]
