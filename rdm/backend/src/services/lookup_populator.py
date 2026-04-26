"""Lookup Table Auto-Population.

Detects lookup/reference tables (small tables referenced by FKs), extracts
unique values from source data, inserts missing values before the main ETL,
and caches lookup table contents for FK resolution.

Error codes: RDM-3160..RDM-3179
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.services.relationship_handler import ForeignKeyRelation

logger = structlog.get_logger(__name__)

# Heuristic: a table with fewer than this many rows is likely a lookup table
DEFAULT_LOOKUP_TABLE_MAX_ROWS = 1000
# Heuristic: a table referenced by at least this many FKs is likely a lookup
DEFAULT_MIN_FK_REFERENCES = 1


@dataclass
class LookupTableInfo:
    """Metadata about a detected lookup table."""

    table: str
    pk_column: str
    display_column: str
    row_count: int = 0
    fk_reference_count: int = 0
    is_confirmed_lookup: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "pk_column": self.pk_column,
            "display_column": self.display_column,
            "row_count": self.row_count,
            "fk_reference_count": self.fk_reference_count,
            "is_confirmed_lookup": self.is_confirmed_lookup,
        }


@dataclass
class PopulationResult:
    """Result of a lookup table population operation."""

    table: str
    existing_count: int = 0
    new_values_inserted: int = 0
    total_after: int = 0
    new_values: list[Any] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "existing_count": self.existing_count,
            "new_values_inserted": self.new_values_inserted,
            "total_after": self.total_after,
            "new_values_sample": self.new_values[:20],
        }


class LookupPopulator:
    """Detect and populate lookup tables before main ETL."""

    def __init__(self) -> None:
        self._cache: dict[str, dict[Any, Any]] = {}

    # ── Lookup Table Detection ────────────────────────────────────────────

    def detect_lookup_tables(
        self,
        schema: dict[str, Any],
        relations: list[ForeignKeyRelation],
        *,
        max_rows: int = DEFAULT_LOOKUP_TABLE_MAX_ROWS,
        min_fk_refs: int = DEFAULT_MIN_FK_REFERENCES,
    ) -> list[LookupTableInfo]:
        """Identify likely lookup tables from schema and FK relationships.

        A lookup table is one that:
        - Is referenced by at least `min_fk_refs` foreign keys
        - Has relatively few unique values
        - Typically has a simple structure (id, name/code, maybe description)
        """
        # Count FK references per target table
        ref_counts: dict[str, int] = {}
        ref_details: dict[str, list[ForeignKeyRelation]] = {}
        for rel in relations:
            ref_counts[rel.target_table] = ref_counts.get(rel.target_table, 0) + 1
            ref_details.setdefault(rel.target_table, []).append(rel)

        lookup_tables: list[LookupTableInfo] = []
        tables = schema.get("tables", {})

        for table_name, count in ref_counts.items():
            if count < min_fk_refs:
                continue

            table_def = tables.get(table_name, {})
            columns = table_def.get("columns", {})
            row_count = table_def.get("row_count", 0)

            # Skip large tables
            if row_count > max_rows:
                continue

            # Find PK and a display column
            pk_column = self._find_pk_column(columns)
            display_column = self._find_display_column(columns, pk_column)

            if pk_column and display_column:
                info = LookupTableInfo(
                    table=table_name,
                    pk_column=pk_column,
                    display_column=display_column,
                    row_count=row_count,
                    fk_reference_count=count,
                    is_confirmed_lookup=(
                        count >= 2 and row_count < max_rows // 2
                    ),
                )
                lookup_tables.append(info)

        logger.info(
            "lookup_tables_detected",
            count=len(lookup_tables),
            tables=[lt.table for lt in lookup_tables],
        )
        return lookup_tables

    # ── Extract Unique Values from Source ──────────────────────────────────

    def extract_unique_values(
        self,
        source_rows: list[dict[str, Any]],
        source_column: str,
    ) -> list[Any]:
        """Extract unique non-null values from a source data column.

        Returns:
            Sorted list of unique values.
        """
        seen: set[Any] = set()
        values: list[Any] = []

        for row in source_rows:
            val = row.get(source_column)
            if val is not None and val not in seen:
                seen.add(val)
                values.append(val)

        return sorted(values, key=str)

    # ── Populate Lookup Table ─────────────────────────────────────────────

    async def populate(
        self,
        session: AsyncSession,
        lookup_info: LookupTableInfo,
        values: list[Any],
        *,
        dialect: str = "postgresql",
        extra_columns: dict[str, Any] | None = None,
    ) -> PopulationResult:
        """Insert missing values into a lookup table.

        Args:
            session: Database session.
            lookup_info: The lookup table metadata.
            values: Unique values to ensure exist.
            dialect: 'postgresql' or 'mysql'.
            extra_columns: Optional static columns to include in each insert.
        """
        result = PopulationResult(table=lookup_info.table)

        # Fetch existing values
        existing = await self._fetch_existing_values(
            session, lookup_info.table, lookup_info.display_column
        )
        existing_set = set(existing.values())
        result.existing_count = len(existing_set)

        # Find missing values
        missing = [v for v in values if v not in existing_set]

        if not missing:
            result.total_after = result.existing_count
            logger.info(
                "lookup_table_already_complete",
                table=lookup_info.table,
                existing=result.existing_count,
            )
            return result

        # Insert missing values
        columns = [lookup_info.display_column]
        if extra_columns:
            columns.extend(extra_columns.keys())

        for value in missing:
            params: dict[str, Any] = {lookup_info.display_column: value}
            if extra_columns:
                params.update(extra_columns)

            col_list = ", ".join(params.keys())
            placeholders = ", ".join(f":{k}" for k in params)

            if dialect == "postgresql":
                sql = (
                    f"INSERT INTO {lookup_info.table} ({col_list}) "
                    f"VALUES ({placeholders}) "
                    f"ON CONFLICT ({lookup_info.display_column}) DO NOTHING "
                    f"RETURNING {lookup_info.pk_column}"
                )
            elif dialect == "mysql":
                sql = (
                    f"INSERT IGNORE INTO {lookup_info.table} ({col_list}) "
                    f"VALUES ({placeholders})"
                )
            else:
                raise ValueError(f"Unsupported dialect: {dialect}")

            await session.execute(text(sql), params)
            result.new_values_inserted += 1
            result.new_values.append(value)

        result.total_after = result.existing_count + result.new_values_inserted

        # Refresh cache
        await self.refresh_cache(session, lookup_info)

        logger.info(
            "lookup_table_populated",
            table=lookup_info.table,
            existing=result.existing_count,
            new=result.new_values_inserted,
            total=result.total_after,
        )

        return result

    # ── Cache Management ──────────────────────────────────────────────────

    async def refresh_cache(
        self,
        session: AsyncSession,
        lookup_info: LookupTableInfo,
    ) -> dict[Any, Any]:
        """Load and cache the full lookup table: display_value -> pk."""
        mapping = await self._fetch_existing_values(
            session, lookup_info.table,
            lookup_info.display_column,
            pk_column=lookup_info.pk_column,
        )
        # Cache as display_value -> pk_id
        inverted = {v: k for k, v in mapping.items()}
        self._cache[lookup_info.table] = inverted
        logger.debug(
            "lookup_cache_refreshed",
            table=lookup_info.table,
            entries=len(inverted),
        )
        return inverted

    def get_cached_lookup(self, table: str) -> dict[Any, Any]:
        """Get the cached display_value -> pk mapping for a lookup table."""
        return self._cache.get(table, {})

    def clear_cache(self) -> None:
        """Clear all lookup caches."""
        self._cache.clear()

    # ── Internal Helpers ──────────────────────────────────────────────────

    async def _fetch_existing_values(
        self,
        session: AsyncSession,
        table: str,
        display_column: str,
        pk_column: str = "id",
    ) -> dict[Any, Any]:
        """Fetch existing rows from a lookup table. Returns pk -> display_value."""
        sql = f"SELECT {pk_column}, {display_column} FROM {table}"
        result = await session.execute(text(sql))
        rows = result.fetchall()
        return {row[0]: row[1] for row in rows}

    @staticmethod
    def _find_pk_column(columns: dict[str, Any]) -> str | None:
        """Find the primary key column from a columns definition."""
        for col_name, col_def in columns.items():
            if col_def.get("primary_key", False):
                return col_name
        # Fallback: look for common PK names
        for candidate in ("id", "pk", "ID"):
            if candidate in columns:
                return candidate
        return None

    @staticmethod
    def _find_display_column(
        columns: dict[str, Any],
        pk_column: str | None,
    ) -> str | None:
        """Find the best display column for a lookup table.

        Prefers columns named 'name', 'code', 'label', 'title', 'value'.
        """
        preferred = ("name", "code", "label", "title", "value", "description")
        for candidate in preferred:
            if candidate in columns and candidate != pk_column:
                return candidate

        # Fallback: first non-PK string column
        for col_name, col_def in columns.items():
            if col_name == pk_column:
                continue
            col_type = str(col_def.get("type", "")).lower()
            if any(t in col_type for t in ("varchar", "text", "char", "string")):
                return col_name

        return None


# Module-level singleton
lookup_populator = LookupPopulator()
