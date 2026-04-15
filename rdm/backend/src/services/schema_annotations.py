"""Schema annotation service.

Allows users to:
    - Add descriptions and tags to tables and columns
    - Import existing DB column/table comments
    - Store annotations in the RDM database (not the target DB)
    - Query annotations by connection, table, or column

Annotations are persisted via the RDM internal database and associated
with a connection_id + table_name + optional column_name.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from src.cache.strategy import cache_delete, cache_get, cache_key, cache_set
from src.errors.base import NotFoundError, ValidationError
from src.models.connection import Connection, DatabaseType
from src.services.db_connector import get_target_engine
from src.services.introspector import introspect_schema

logger = structlog.get_logger(__name__)

ANNOTATION_CACHE_TTL = 600  # 10 minutes


# ── Data structures ───────────────────────────────────────────────────────


class Annotation:
    """A single annotation on a table or column."""

    def __init__(
        self,
        connection_id: uuid.UUID,
        table_name: str,
        column_name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.connection_id = connection_id
        self.table_name = table_name
        self.column_name = column_name
        self.description = description
        self.tags = tags or []
        self.metadata = metadata or {}
        self.created_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "connection_id": str(self.connection_id),
            "table_name": self.table_name,
            "column_name": self.column_name,
            "description": self.description,
            "tags": self.tags,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Annotation:
        ann = cls(
            connection_id=uuid.UUID(data["connection_id"]),
            table_name=data["table_name"],
            column_name=data.get("column_name"),
            description=data.get("description"),
            tags=data.get("tags", []),
            metadata=data.get("metadata", {}),
        )
        if "created_at" in data:
            ann.created_at = datetime.fromisoformat(data["created_at"])
        if "updated_at" in data:
            ann.updated_at = datetime.fromisoformat(data["updated_at"])
        return ann


# ── Annotation storage (Redis-backed for now) ────────────────────────────
#
# Production path: move to a dedicated `schema_annotations` DB table.
# For Phase 2, annotations are stored in Redis with JSON serialization
# and a long TTL. This trades durability for simplicity at the MVP stage.


def _annotation_key(connection_id: uuid.UUID, table_name: str, column_name: str | None = None) -> str:
    parts = ["annotation", str(connection_id), table_name]
    if column_name:
        parts.append(column_name)
    return cache_key(*parts)


def _annotations_list_key(connection_id: uuid.UUID) -> str:
    return cache_key("annotations_index", str(connection_id))


async def set_annotation(
    connection_id: uuid.UUID,
    table_name: str,
    *,
    column_name: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Annotation:
    """Create or update an annotation for a table or column.

    If an annotation already exists for the same (connection, table, column),
    it is overwritten.
    """
    ann = Annotation(
        connection_id=connection_id,
        table_name=table_name,
        column_name=column_name,
        description=description,
        tags=tags,
        metadata=metadata,
    )

    # Check if existing annotation — preserve created_at
    ck = _annotation_key(connection_id, table_name, column_name)
    existing = await cache_get(ck)
    if existing:
        ann.created_at = datetime.fromisoformat(existing["created_at"])

    await cache_set(ck, ann.to_dict(), ttl=86400)  # 24h TTL

    # Update the annotations index for this connection
    await _add_to_index(connection_id, table_name, column_name)

    target = f"{table_name}.{column_name}" if column_name else table_name
    logger.info(
        "annotation_set",
        connection_id=str(connection_id),
        target=target,
    )
    return ann


async def get_annotation(
    connection_id: uuid.UUID,
    table_name: str,
    column_name: str | None = None,
) -> Annotation | None:
    """Get a single annotation by (connection, table, column)."""
    ck = _annotation_key(connection_id, table_name, column_name)
    data = await cache_get(ck)
    if data is None:
        return None
    return Annotation.from_dict(data)


async def get_table_annotations(
    connection_id: uuid.UUID,
    table_name: str,
) -> list[Annotation]:
    """Get all annotations for a table (table-level + all columns)."""
    index = await _get_index(connection_id)
    annotations: list[Annotation] = []

    for entry in index:
        if entry["table_name"] != table_name:
            continue
        ann = await get_annotation(
            connection_id, entry["table_name"], entry.get("column_name")
        )
        if ann:
            annotations.append(ann)

    return annotations


async def get_all_annotations(
    connection_id: uuid.UUID,
) -> list[Annotation]:
    """Get all annotations for a connection."""
    index = await _get_index(connection_id)
    annotations: list[Annotation] = []

    for entry in index:
        ann = await get_annotation(
            connection_id, entry["table_name"], entry.get("column_name")
        )
        if ann:
            annotations.append(ann)

    return annotations


async def delete_annotation(
    connection_id: uuid.UUID,
    table_name: str,
    column_name: str | None = None,
) -> bool:
    """Delete a single annotation."""
    ck = _annotation_key(connection_id, table_name, column_name)
    result = await cache_delete(ck)
    if result:
        await _remove_from_index(connection_id, table_name, column_name)
    return result


# ── Index management ─────────────────────────────────────────────────────


async def _get_index(connection_id: uuid.UUID) -> list[dict[str, Any]]:
    """Get the annotation index for a connection."""
    ck = _annotations_list_key(connection_id)
    data = await cache_get(ck)
    return data if isinstance(data, list) else []


async def _add_to_index(
    connection_id: uuid.UUID,
    table_name: str,
    column_name: str | None,
) -> None:
    """Add an entry to the annotation index."""
    index = await _get_index(connection_id)
    entry = {"table_name": table_name, "column_name": column_name}

    # Avoid duplicates
    if entry not in index:
        index.append(entry)
        ck = _annotations_list_key(connection_id)
        await cache_set(ck, index, ttl=86400)


async def _remove_from_index(
    connection_id: uuid.UUID,
    table_name: str,
    column_name: str | None,
) -> None:
    """Remove an entry from the annotation index."""
    index = await _get_index(connection_id)
    entry = {"table_name": table_name, "column_name": column_name}
    if entry in index:
        index.remove(entry)
        ck = _annotations_list_key(connection_id)
        await cache_set(ck, index, ttl=86400)


# ── Import existing DB comments ──────────────────────────────────────────


async def import_db_comments(
    connection: Connection,
) -> dict[str, Any]:
    """Import existing column/table comments from the target database.

    Reads comments that were set via SQL (COMMENT ON ...) and creates
    annotations for them in RDM.

    Returns:
        {"imported": <count>, "tables_scanned": <count>}
    """
    schema = await introspect_schema(connection)
    imported = 0
    tables_scanned = 0

    for table_name, table_info in schema.get("tables", {}).items():
        tables_scanned += 1

        for col_info in table_info.get("columns", []):
            comment = col_info.get("comment")
            if comment:
                await set_annotation(
                    connection_id=connection.id,
                    table_name=table_name,
                    column_name=col_info["name"],
                    description=comment,
                    metadata={"source": "database_comment"},
                )
                imported += 1

    logger.info(
        "db_comments_imported",
        connection_id=str(connection.id),
        imported=imported,
        tables_scanned=tables_scanned,
    )

    return {
        "imported": imported,
        "tables_scanned": tables_scanned,
    }
