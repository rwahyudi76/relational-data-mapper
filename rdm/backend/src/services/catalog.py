"""Data Catalog — auto-generated, searchable, taggable metadata catalog.

Automatically discovers and indexes metadata from connected databases,
making all tables, columns, and relationships searchable and taggable.

Features:
    - Auto-discovery: introspect connected DBs to populate catalog
    - Full-text search across table names, column names, descriptions
    - Tagging: user-defined tags on tables and columns
    - Descriptions: human-readable annotations
    - Freshness tracking: when was metadata last refreshed
    - Statistics: row counts, column cardinality, sample values

Error codes: RDM-9200..RDM-9249
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class CatalogEntryType(str, Enum):
    TABLE = "table"
    VIEW = "view"
    COLUMN = "column"


@dataclass
class CatalogTag:
    """A user-defined tag for catalog entries."""

    name: str
    color: str = "#6B7280"
    created_by: str = ""


@dataclass
class ColumnStats:
    """Statistics for a single column."""

    distinct_count: int = 0
    null_count: int = 0
    null_percentage: float = 0.0
    min_value: str | None = None
    max_value: str | None = None
    avg_length: float | None = None
    sample_values: list[str] = field(default_factory=list)
    data_type: str = ""


@dataclass
class CatalogEntry:
    """A single entry in the data catalog (table or column)."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    connection_id: str = ""
    entry_type: CatalogEntryType = CatalogEntryType.TABLE
    schema_name: str = ""
    table_name: str = ""
    column_name: str | None = None
    data_type: str | None = None
    description: str = ""
    tags: list[CatalogTag] = field(default_factory=list)
    stats: ColumnStats | None = None
    row_count: int | None = None
    is_primary_key: bool = False
    is_foreign_key: bool = False
    fk_references: str | None = None  # "schema.table.column"
    last_refreshed: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class CatalogService:
    """Data catalog with auto-discovery and search.

    TODO: Persist catalog entries to the database (SQLAlchemy model).
    TODO: Add Elasticsearch or pg_trgm for full-text search.
    TODO: Add background refresh via Celery beat.
    """

    def __init__(self) -> None:
        self._entries: dict[str, CatalogEntry] = {}

    async def discover(self, connection_id: str) -> list[CatalogEntry]:
        """Auto-discover metadata from a connected database.

        TODO: Use IntrospectorService to get schemas, tables, columns.
        TODO: Gather column statistics (SELECT COUNT(DISTINCT col), etc.).
        TODO: Detect primary keys, foreign keys, indexes.
        TODO: Merge with existing entries (don't overwrite user descriptions/tags).
        """
        logger.info("catalog_discovery_started", connection_id=connection_id)
        entries: list[CatalogEntry] = []
        # TODO: introspect and populate
        return entries

    async def search(self, query: str, connection_id: str | None = None) -> list[CatalogEntry]:
        """Search catalog entries by name, description, or tag.

        TODO: Implement full-text search with ranking.
        TODO: Support filters: entry_type, schema_name, has_tag.
        TODO: Support fuzzy matching for typo tolerance.
        """
        query_lower = query.lower()
        results = []
        for entry in self._entries.values():
            if connection_id and entry.connection_id != connection_id:
                continue
            searchable = f"{entry.table_name} {entry.column_name or ''} {entry.description}".lower()
            if query_lower in searchable:
                results.append(entry)
        return results

    async def add_tag(self, entry_id: str, tag: CatalogTag) -> CatalogEntry:
        """Add a tag to a catalog entry."""
        entry = self._entries.get(entry_id)
        if not entry:
            raise ValueError(f"Catalog entry {entry_id} not found")
        entry.tags.append(tag)
        logger.info("catalog_tag_added", entry_id=entry_id, tag=tag.name)
        return entry

    async def update_description(self, entry_id: str, description: str) -> CatalogEntry:
        """Update the human-readable description of an entry."""
        entry = self._entries.get(entry_id)
        if not entry:
            raise ValueError(f"Catalog entry {entry_id} not found")
        entry.description = description
        return entry

    async def get_table_profile(self, entry_id: str) -> dict[str, Any]:
        """Get a full profile of a table including column stats.

        TODO: Query actual database for live statistics.
        TODO: Cache profile results with TTL.
        """
        entry = self._entries.get(entry_id)
        if not entry or entry.entry_type != CatalogEntryType.TABLE:
            raise ValueError(f"Table entry {entry_id} not found")
        return {
            "table": entry.table_name,
            "schema": entry.schema_name,
            "row_count": entry.row_count,
            "columns": [],  # TODO: fetch column entries
            "last_refreshed": entry.last_refreshed.isoformat() if entry.last_refreshed else None,
        }

    async def refresh(self, connection_id: str) -> int:
        """Re-discover metadata for a connection, updating existing entries.

        TODO: Diff current catalog vs. live DB schema.
        TODO: Mark removed tables/columns as stale.
        TODO: Update statistics.
        """
        logger.info("catalog_refresh_started", connection_id=connection_id)
        return 0  # TODO: return count of updated entries
