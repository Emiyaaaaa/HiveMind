"""Add pgvector embeddings on memory_items.

Revision ID: 0012_memory_embedding
Revises: 0011_scope_quotas
Create Date: 2026-12-11

The Postgres column width is 1536 and must match
``AGENTFLOW_MEMORY_EMBEDDING_DIMENSIONS``.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0012_memory_embedding"
down_revision = "0011_scope_quotas"
branch_labels = None
depends_on = None

_DIMENSIONS = 1536


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.execute(
            "ALTER TABLE memory_items "
            f"ADD COLUMN embedding vector({_DIMENSIONS})"
        )
        op.execute(
            "CREATE INDEX ix_memory_items_embedding_hnsw "
            "ON memory_items USING hnsw (embedding vector_cosine_ops)"
        )
        return
    op.add_column("memory_items", sa.Column("embedding", sa.JSON(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_memory_items_embedding_hnsw")
    op.drop_column("memory_items", "embedding")
