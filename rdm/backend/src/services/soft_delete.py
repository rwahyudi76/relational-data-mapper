"""Soft-Delete Awareness.

Respects soft-delete patterns (deleted_at, is_active, is_deleted) in target
databases during deduplication and import. Supports skipping deleted rows
during dedup and optionally restoring records on re-import.

Error codes: RDM-3260..RDM-3279
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class SoftDeletePattern(str, Enum):
    """Recognized soft-delete column patterns."""

    DELETED_AT = "deleted_at"       # NULL = active, timestamp = deleted
    IS_DELETED = "is_deleted"       # False = active, True = deleted
    IS_ACTIVE = "is_active"         # True = active, False = deleted
    STATUS = "status"               # 'active' vs 'deleted'/'archived'


class SoftDeleteBehavior(str, Enum):
    """How to handle soft-deleted rows during import."""

    SKIP_DELETED = "skip_deleted"             # Ignore deleted rows in dedup
    INCLUDE_DELETED = "include_deleted"       # Treat deleted rows normally
    RESTORE_ON_REIMPORT = "restore_on_reimport"  # Un-delete if re-imported
    ERROR_ON_DELETED = "error_on_deleted"     # Raise error if matching deleted


@dataclass
class SoftDeleteConfig:
    """Configuration for soft-delete handling on a target table."""

    table: str
    pattern: SoftDeletePattern
    column: str
    behavior: SoftDeleteBehavior = SoftDeleteBehavior.SKIP_DELETED
    active_status_value: str = "active"  # Used when pattern is STATUS
    deleted_status_value: str = "deleted"

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "pattern": self.pattern.value,
            "column": self.column,
            "behavior": self.behavior.value,
        }


@dataclass
class SoftDeleteAnalysis:
    """Analysis of soft-deleted rows in a dataset."""

    table: str
    total_rows: int = 0
    active_rows: int = 0
    deleted_rows: int = 0
    rows_to_restore: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "total_rows": self.total_rows,
            "active_rows": self.active_rows,
            "deleted_rows": self.deleted_rows,
            "rows_to_restore": self.rows_to_restore,
        }


class SoftDeleteHandler:
    """Handle soft-delete awareness in ETL operations."""

    def __init__(self) -> None:
        self._configs: dict[str, SoftDeleteConfig] = {}

    # ── Configuration ─────────────────────────────────────────────────────

    def register_config(self, config: SoftDeleteConfig) -> None:
        """Register a soft-delete configuration for a table."""
        self._configs[config.table] = config
        logger.info(
            "soft_delete_config_registered",
            table=config.table,
            pattern=config.pattern.value,
            behavior=config.behavior.value,
        )

    def get_config(self, table: str) -> SoftDeleteConfig | None:
        """Get the soft-delete config for a table."""
        return self._configs.get(table)

    # ── Pattern Detection ─────────────────────────────────────────────────

    @staticmethod
    def detect_soft_delete_pattern(
        columns: dict[str, Any],
    ) -> SoftDeleteConfig | None:
        """Auto-detect soft-delete pattern from table columns.

        Looks for common soft-delete column names and types.
        """
        for col_name, col_def in columns.items():
            col_type = str(col_def.get("type", "")).lower()
            col_lower = col_name.lower()

            if col_lower == "deleted_at" and any(
                t in col_type for t in ("timestamp", "datetime", "date")
            ):
                return SoftDeleteConfig(
                    table="",  # Caller sets this
                    pattern=SoftDeletePattern.DELETED_AT,
                    column=col_name,
                )

            if col_lower == "is_deleted" and "bool" in col_type:
                return SoftDeleteConfig(
                    table="",
                    pattern=SoftDeletePattern.IS_DELETED,
                    column=col_name,
                )

            if col_lower == "is_active" and "bool" in col_type:
                return SoftDeleteConfig(
                    table="",
                    pattern=SoftDeletePattern.IS_ACTIVE,
                    column=col_name,
                )

            if col_lower == "status" and any(
                t in col_type for t in ("varchar", "text", "enum", "string")
            ):
                return SoftDeleteConfig(
                    table="",
                    pattern=SoftDeletePattern.STATUS,
                    column=col_name,
                )

        return None

    # ── Row Filtering ─────────────────────────────────────────────────────

    def is_row_deleted(
        self,
        row: dict[str, Any],
        config: SoftDeleteConfig,
    ) -> bool:
        """Check if a row is soft-deleted based on the config pattern."""
        value = row.get(config.column)

        if config.pattern == SoftDeletePattern.DELETED_AT:
            return value is not None

        if config.pattern == SoftDeletePattern.IS_DELETED:
            return bool(value)

        if config.pattern == SoftDeletePattern.IS_ACTIVE:
            return not bool(value)

        if config.pattern == SoftDeletePattern.STATUS:
            return str(value).lower() == config.deleted_status_value.lower()

        return False

    def filter_active_rows(
        self,
        rows: list[dict[str, Any]],
        config: SoftDeleteConfig,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Split rows into active and deleted.

        Returns:
            Tuple of (active_rows, deleted_rows).
        """
        active: list[dict[str, Any]] = []
        deleted: list[dict[str, Any]] = []

        for row in rows:
            if self.is_row_deleted(row, config):
                deleted.append(row)
            else:
                active.append(row)

        logger.info(
            "soft_delete_filter_applied",
            table=config.table,
            total=len(rows),
            active=len(active),
            deleted=len(deleted),
        )

        return active, deleted

    def apply_behavior(
        self,
        existing_rows: list[dict[str, Any]],
        incoming_rows: list[dict[str, Any]],
        config: SoftDeleteConfig,
        unique_columns: list[str],
    ) -> SoftDeleteAnalysis:
        """Apply soft-delete behavior to the import operation.

        Args:
            existing_rows: Current rows in the target table.
            incoming_rows: New rows being imported.
            config: Soft-delete configuration.
            unique_columns: Columns used for matching existing to incoming.

        Returns:
            Analysis of what will happen to deleted rows.
        """
        analysis = SoftDeleteAnalysis(
            table=config.table,
            total_rows=len(existing_rows),
        )

        # Classify existing rows
        active_existing, deleted_existing = self.filter_active_rows(
            existing_rows, config
        )
        analysis.active_rows = len(active_existing)
        analysis.deleted_rows = len(deleted_existing)

        if config.behavior == SoftDeleteBehavior.RESTORE_ON_REIMPORT:
            # Build set of incoming unique keys
            incoming_keys = {
                tuple(row.get(col) for col in unique_columns)
                for row in incoming_rows
            }
            # Count deleted rows that match incoming data
            for deleted_row in deleted_existing:
                key = tuple(deleted_row.get(col) for col in unique_columns)
                if key in incoming_keys:
                    analysis.rows_to_restore += 1

        logger.info(
            "soft_delete_analysis_complete",
            table=config.table,
            active=analysis.active_rows,
            deleted=analysis.deleted_rows,
            to_restore=analysis.rows_to_restore,
        )

        return analysis

    # ── SQL Clause Generation ─────────────────────────────────────────────

    def build_active_filter_sql(
        self,
        config: SoftDeleteConfig,
    ) -> str:
        """Generate SQL WHERE clause to filter only active rows."""
        if config.pattern == SoftDeletePattern.DELETED_AT:
            return f"{config.column} IS NULL"

        if config.pattern == SoftDeletePattern.IS_DELETED:
            return f"{config.column} = FALSE"

        if config.pattern == SoftDeletePattern.IS_ACTIVE:
            return f"{config.column} = TRUE"

        if config.pattern == SoftDeletePattern.STATUS:
            return f"{config.column} = '{config.active_status_value}'"

        raise ValueError(f"Unknown soft-delete pattern: {config.pattern}")

    def build_restore_sql(
        self,
        config: SoftDeleteConfig,
        table: str,
        unique_columns: list[str],
    ) -> str:
        """Generate SQL UPDATE to restore (un-delete) a row."""
        where_clause = " AND ".join(f"{col} = :{col}" for col in unique_columns)

        if config.pattern == SoftDeletePattern.DELETED_AT:
            return (
                f"UPDATE {table} SET {config.column} = NULL "
                f"WHERE {where_clause}"
            )

        if config.pattern == SoftDeletePattern.IS_DELETED:
            return (
                f"UPDATE {table} SET {config.column} = FALSE "
                f"WHERE {where_clause}"
            )

        if config.pattern == SoftDeletePattern.IS_ACTIVE:
            return (
                f"UPDATE {table} SET {config.column} = TRUE "
                f"WHERE {where_clause}"
            )

        if config.pattern == SoftDeletePattern.STATUS:
            return (
                f"UPDATE {table} SET {config.column} = '{config.active_status_value}' "
                f"WHERE {where_clause}"
            )

        raise ValueError(f"Unknown soft-delete pattern: {config.pattern}")


# Module-level singleton
soft_delete_handler = SoftDeleteHandler()
