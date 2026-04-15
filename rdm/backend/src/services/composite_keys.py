"""Composite Key Support.

Handles unique keys of 2+ columns for deduplication, FK resolution, and upsert
operations. Provides key extraction, comparison, and SQL generation for
composite constraints.

Error codes: RDM-3180..RDM-3199
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CompositeKeyDef:
    """Definition of a composite key (2+ columns)."""

    table: str
    columns: tuple[str, ...]
    name: str | None = None

    def __post_init__(self) -> None:
        if len(self.columns) < 2:
            raise ValueError(
                f"Composite key must have at least 2 columns, "
                f"got {len(self.columns)}: {self.columns}"
            )

    @property
    def column_count(self) -> int:
        return len(self.columns)


@dataclass
class CompositeKeyMatch:
    """Result of a composite key match operation."""

    key_def: CompositeKeyDef
    source_values: tuple[Any, ...]
    target_values: tuple[Any, ...] | None = None
    target_pk: Any = None
    matched: bool = False


class CompositeKeyHandler:
    """Handle composite key operations for dedup, FK resolution, and upsert."""

    def __init__(self) -> None:
        self._key_defs: dict[str, list[CompositeKeyDef]] = {}
        self._index: dict[str, dict[tuple[Any, ...], Any]] = {}

    # ── Key Definition Management ─────────────────────────────────────────

    def register_key(
        self,
        table: str,
        columns: list[str] | tuple[str, ...],
        *,
        name: str | None = None,
    ) -> CompositeKeyDef:
        """Register a composite key for a table."""
        key_def = CompositeKeyDef(
            table=table,
            columns=tuple(columns),
            name=name or f"ck_{table}_{'_'.join(columns)}",
        )
        self._key_defs.setdefault(table, []).append(key_def)
        logger.info(
            "composite_key_registered",
            table=table,
            columns=list(columns),
        )
        return key_def

    def get_keys(self, table: str) -> list[CompositeKeyDef]:
        """Get all registered composite keys for a table."""
        return self._key_defs.get(table, [])

    # ── Key Extraction ────────────────────────────────────────────────────

    @staticmethod
    def extract_key_values(
        row: dict[str, Any],
        key_def: CompositeKeyDef,
    ) -> tuple[Any, ...]:
        """Extract composite key values from a row dict."""
        return tuple(row.get(col) for col in key_def.columns)

    @staticmethod
    def extract_key_values_batch(
        rows: list[dict[str, Any]],
        key_def: CompositeKeyDef,
    ) -> list[tuple[Any, ...]]:
        """Extract composite key values from multiple rows."""
        return [
            tuple(row.get(col) for col in key_def.columns)
            for row in rows
        ]

    # ── Composite Key Index ───────────────────────────────────────────────

    def build_index(
        self,
        table: str,
        key_def: CompositeKeyDef,
        rows: list[dict[str, Any]],
        pk_column: str = "id",
    ) -> dict[tuple[Any, ...], Any]:
        """Build an in-memory index: composite_key_tuple -> pk_value.

        Useful for fast FK resolution and dedup against existing data.
        """
        index: dict[tuple[Any, ...], Any] = {}

        for row in rows:
            key_vals = self.extract_key_values(row, key_def)
            pk_val = row.get(pk_column)

            if any(v is None for v in key_vals):
                continue

            if key_vals in index:
                logger.debug(
                    "composite_key_duplicate_in_index",
                    table=table,
                    key=key_vals,
                )
            index[key_vals] = pk_val

        cache_key = f"{table}:{key_def.name or ','.join(key_def.columns)}"
        self._index[cache_key] = index

        logger.info(
            "composite_key_index_built",
            table=table,
            columns=list(key_def.columns),
            entries=len(index),
        )
        return index

    def lookup_pk(
        self,
        table: str,
        key_def: CompositeKeyDef,
        key_values: tuple[Any, ...],
    ) -> Any | None:
        """Look up a PK by composite key values from the cached index."""
        cache_key = f"{table}:{key_def.name or ','.join(key_def.columns)}"
        index = self._index.get(cache_key, {})
        return index.get(key_values)

    # ── Dedup with Composite Keys ─────────────────────────────────────────

    def find_duplicates(
        self,
        rows: list[dict[str, Any]],
        key_def: CompositeKeyDef,
    ) -> dict[tuple[Any, ...], list[int]]:
        """Find rows with duplicate composite key values.

        Returns:
            Dict mapping composite key tuple to list of row indices.
        """
        groups: dict[tuple[Any, ...], list[int]] = {}

        for idx, row in enumerate(rows):
            key_vals = self.extract_key_values(row, key_def)
            groups.setdefault(key_vals, []).append(idx)

        # Filter to only duplicates
        return {k: v for k, v in groups.items() if len(v) > 1}

    # ── FK Resolution with Composite Keys ─────────────────────────────────

    def resolve_composite_fk(
        self,
        row: dict[str, Any],
        source_columns: list[str],
        key_def: CompositeKeyDef,
        target_index: dict[tuple[Any, ...], Any],
        fk_column: str,
    ) -> dict[str, Any]:
        """Resolve a composite FK for a single row.

        Looks up the target PK using composite source columns and sets the FK.
        """
        source_vals = tuple(row.get(col) for col in source_columns)
        pk = target_index.get(source_vals)

        if pk is not None:
            row[fk_column] = pk
        else:
            logger.debug(
                "composite_fk_not_resolved",
                source_columns=source_columns,
                source_values=source_vals,
                target_table=key_def.table,
            )

        return row

    def batch_resolve_composite_fk(
        self,
        rows: list[dict[str, Any]],
        source_columns: list[str],
        key_def: CompositeKeyDef,
        target_index: dict[tuple[Any, ...], Any],
        fk_column: str,
    ) -> tuple[list[dict[str, Any]], int, int]:
        """Resolve composite FK for a batch of rows.

        Returns:
            Tuple of (rows, resolved_count, unresolved_count).
        """
        resolved = 0
        unresolved = 0

        for row in rows:
            source_vals = tuple(row.get(col) for col in source_columns)
            pk = target_index.get(source_vals)

            if pk is not None:
                row[fk_column] = pk
                resolved += 1
            else:
                unresolved += 1

        logger.info(
            "composite_fk_batch_resolved",
            fk_column=fk_column,
            resolved=resolved,
            unresolved=unresolved,
        )
        return rows, resolved, unresolved

    # ── SQL Generation ────────────────────────────────────────────────────

    def build_composite_upsert_sql(
        self,
        table: str,
        columns: list[str],
        key_def: CompositeKeyDef,
        update_columns: list[str] | None = None,
        *,
        dialect: str = "postgresql",
    ) -> str:
        """Generate upsert SQL with a composite unique constraint.

        Args:
            table: Target table.
            columns: All columns to insert.
            key_def: The composite key definition.
            update_columns: Columns to update on conflict.
            dialect: 'postgresql' or 'mysql'.
        """
        col_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)

        if update_columns is None:
            update_columns = [c for c in columns if c not in key_def.columns]

        if dialect == "postgresql":
            conflict_cols = ", ".join(key_def.columns)
            if update_columns:
                set_clause = ", ".join(
                    f"{c} = EXCLUDED.{c}" for c in update_columns
                )
                return (
                    f"INSERT INTO {table} ({col_list}) "
                    f"VALUES ({placeholders}) "
                    f"ON CONFLICT ({conflict_cols}) "
                    f"DO UPDATE SET {set_clause}"
                )
            return (
                f"INSERT INTO {table} ({col_list}) "
                f"VALUES ({placeholders}) "
                f"ON CONFLICT ({conflict_cols}) DO NOTHING"
            )

        elif dialect == "mysql":
            if update_columns:
                set_clause = ", ".join(
                    f"{c} = VALUES({c})" for c in update_columns
                )
                return (
                    f"INSERT INTO {table} ({col_list}) "
                    f"VALUES ({placeholders}) "
                    f"ON DUPLICATE KEY UPDATE {set_clause}"
                )
            return (
                f"INSERT IGNORE INTO {table} ({col_list}) "
                f"VALUES ({placeholders})"
            )

        raise ValueError(f"Unsupported dialect: {dialect}")

    def build_composite_where_clause(
        self,
        key_def: CompositeKeyDef,
        *,
        param_prefix: str = "",
    ) -> str:
        """Build a WHERE clause matching on composite key columns.

        Returns SQL fragment like: col1 = :col1 AND col2 = :col2
        """
        conditions = []
        for col in key_def.columns:
            param = f"{param_prefix}{col}" if param_prefix else col
            conditions.append(f"{col} = :{param}")
        return " AND ".join(conditions)

    # ── Cache ─────────────────────────────────────────────────────────────

    def clear_index(self, table: str | None = None) -> None:
        """Clear composite key indexes."""
        if table:
            keys_to_remove = [
                k for k in self._index if k.startswith(f"{table}:")
            ]
            for k in keys_to_remove:
                del self._index[k]
        else:
            self._index.clear()


# Module-level singleton
composite_key_handler = CompositeKeyHandler()
