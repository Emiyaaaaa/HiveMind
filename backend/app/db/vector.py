"""pgvector column type and extension bootstrap.

SQLite (tests and zero-config dev) stores the same value as JSON. Postgres
stores ``vector(N)`` and can order by cosine distance. The extension must
exist before ``create_all`` or Alembic adds the column.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import JSON, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings


class EmbeddingColumn(TypeDecorator):
    """Float vector. ``vector(N)`` on Postgres, JSON everywhere else."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):  # type: ignore[no-untyped-def]
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            return Vector(get_settings().memory_embedding_dimensions)
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Any, dialect) -> list[float] | None:  # type: ignore[no-untyped-def]
        if value is None:
            return None
        return [float(item) for item in value]

    def process_result_value(self, value: Any, dialect) -> list[float] | None:  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if isinstance(value, str):
            value = json.loads(value)
        return [float(item) for item in value]


def format_vector_literal(values: list[float]) -> str:
    """Render a vector as a pgvector literal. Only finite floats are allowed."""
    parts: list[str] = []
    for value in values:
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("embedding has a non-finite value")
        parts.append(format(number, ".8f"))
    return "[" + ",".join(parts) + "]"


def ensure_pgvector_sync(connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


async def ensure_pgvector(connection: AsyncConnection) -> None:
    if connection.dialect.name != "postgresql":
        return
    await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
