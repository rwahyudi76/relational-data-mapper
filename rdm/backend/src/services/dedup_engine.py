"""Deduplication Engine.

Handles duplicate detection, conflict resolution strategies, and generates
SQL clauses for PostgreSQL ON CONFLICT and MySQL ON DUPLICATE KEY UPDATE.

Error codes: RDM-3120..RDM-3139
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class DedupStrategy(str, Enum):
    """How to handle duplicates during import."""

    INSERT_SKIP = "insert_skip"  # Skip if exists
    INSERT_UPDATE = "insert_update"  # Update non-key columns if exists
    UPSERT = "upsert"  # Insert or update all columns
    KEEP_NEWEST = "keep_newest"  # Keep row with latest timestamp
    KEEP_OLDEST = "keep_oldest"  # Keep row with earliest timestamp


@dataclass(frozen=True)
class UniqueKeyDef:
    """Definition of a unique key for dedup purposes."""

    table: str
    columns: tuple[str, ...]
    name: str | None = None

    @property
    def is_composite(self) -> bool:
        return len(self.columns) > 1


@dataclass
class DuplicateGroup:
    """A group of rows sharing the same unique key values."""

    key_values: tuple[Any, ...]
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_indices: list[int] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.rows)

    @property
    def is_duplicate(self) -> bool:
        return self.count > 1


@dataclass
class DedupReport:
    """Report of deduplication analysis and actions."""

    table: str
    unique_key: UniqueKeyDef
    strategy: DedupStrategy
    total_source_rows: int = 0
    unique_rows: int = 0
    duplicate_groups: int = 0
    total_duplicates: int = 0
    rows_to_insert: int = 0
    rows_to_update: int = 0
    rows_to_skip: int = 0
    sample_duplicates: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "unique_key": list(self.unique_key.columns),
            "strategy": self.strategy.value,
            "total_source_rows": self.total_source_rows,
            "unique_rows": self.unique_rows,
            "duplicate_groups": self.duplicate_groups,
            "total_duplicates": self.total_duplicates,
            "rows_to_insert": self.rows_to_insert,
            "rows_to_update": self.rows_to_update,
            "rows_to_skip": self.rows_to_skip,
            "sample_duplicates": self.sample_duplicates[:10],
        }


class DedupEngine:
    """Deduplication logic for ETL imports."""

    def __init__(self) -> None:
        self._unique_keys: dict[str, list[UniqueKeyDef]] = defaultdict(list)

    # ── Key Registration ──────────────────────────────────────────────────

    def register_unique_key(
        self,
        table: str,
        columns: list[str] | tuple[str, ...],
        *,
        name: str | None = None,
    ) -> UniqueKeyDef:
        """Register a unique key definition for a target table."""
        key_def = UniqueKeyDef(
            table=table,
            columns=tuple(columns),
            name=name or f"uq_{table}_{'_'.join(columns)}",
        )
        self._unique_keys[table].append(key_def)
        logger.info(
            "unique_key_registered",
            table=table,
            columns=list(columns),
            name=key_def.name,
        )
        return key_def

    def get_unique_keys(self, table: str) -> list[UniqueKeyDef]:
        """Get all registered unique keys for a table."""
        return self._unique_keys.get(table, [])

    # ── Duplicate Detection ───────────────────────────────────────────────

    def detect_duplicates(
        self,
        rows: list[dict[str, Any]],
        unique_key: UniqueKeyDef,
    ) -> dict[tuple[Any, ...], DuplicateGroup]:
        """Find duplicate rows based on a unique key.

        Returns:
            Dict mapping key values to DuplicateGroup.
        """
        groups: dict[tuple[Any, ...], DuplicateGroup] = {}

        for idx, row in enumerate(rows):
            key_vals = tuple(row.get(col) for col in unique_key.columns)

            if key_vals not in groups:
                groups[key_vals] = DuplicateGroup(key_values=key_vals)

            groups[key_vals].rows.append(row)
            groups[key_vals].row_indices.append(idx)

        return groups

    def pre_import_analysis(
        self,
        rows: list[dict[str, Any]],
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        *,
        timestamp_column: str | None = None,
    ) -> DedupReport:
        """Analyze duplicates before import and produce a report.

        Args:
            rows: Source data rows.
            unique_key: Which columns form the unique key.
            strategy: Chosen dedup strategy.
            timestamp_column: Column used for KEEP_NEWEST/KEEP_OLDEST.
        """
        groups = self.detect_duplicates(rows, unique_key)

        dup_groups = {k: v for k, v in groups.items() if v.is_duplicate}

        report = DedupReport(
            table=unique_key.table,
            unique_key=unique_key,
            strategy=strategy,
            total_source_rows=len(rows),
            unique_rows=len(groups),
            duplicate_groups=len(dup_groups),
            total_duplicates=sum(g.count - 1 for g in dup_groups.values()),
        )

        # Calculate action counts based on strategy
        if strategy == DedupStrategy.INSERT_SKIP:
            report.rows_to_insert = len(groups)
            report.rows_to_skip = report.total_duplicates
        elif strategy in (DedupStrategy.INSERT_UPDATE, DedupStrategy.UPSERT):
            report.rows_to_insert = len(groups) - len(dup_groups)
            report.rows_to_update = len(dup_groups)
            report.rows_to_skip = report.total_duplicates - len(dup_groups)
        elif strategy in (DedupStrategy.KEEP_NEWEST, DedupStrategy.KEEP_OLDEST):
            report.rows_to_insert = len(groups)
            report.rows_to_skip = report.total_duplicates

        # Sample duplicates for reporting
        for key_vals, group in list(dup_groups.items())[:5]:
            report.sample_duplicates.append({
                "key_values": {
                    col: val
                    for col, val in zip(unique_key.columns, key_vals)
                },
                "duplicate_count": group.count,
                "row_indices": group.row_indices,
            })

        logger.info(
            "dedup_analysis_complete",
            table=unique_key.table,
            strategy=strategy.value,
            total_rows=report.total_source_rows,
            unique_rows=report.unique_rows,
            duplicates=report.total_duplicates,
        )

        return report

    # ── Row Deduplication ─────────────────────────────────────────────────

    def deduplicate_rows(
        self,
        rows: list[dict[str, Any]],
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        *,
        timestamp_column: str | None = None,
        update_columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Deduplicate rows based on strategy. Returns the surviving rows.

        For INSERT_SKIP: keeps the first occurrence.
        For KEEP_NEWEST/KEEP_OLDEST: selects by timestamp_column.
        For INSERT_UPDATE/UPSERT: keeps the last occurrence (latest wins).
        """
        groups = self.detect_duplicates(rows, unique_key)
        result: list[dict[str, Any]] = []

        for key_vals, group in groups.items():
            if not group.is_duplicate:
                result.append(group.rows[0])
                continue

            if strategy == DedupStrategy.INSERT_SKIP:
                result.append(group.rows[0])

            elif strategy == DedupStrategy.KEEP_NEWEST:
                if not timestamp_column:
                    raise ValueError(
                        "KEEP_NEWEST strategy requires timestamp_column"
                    )
                winner = max(
                    group.rows,
                    key=lambda r: r.get(timestamp_column, ""),
                )
                result.append(winner)

            elif strategy == DedupStrategy.KEEP_OLDEST:
                if not timestamp_column:
                    raise ValueError(
                        "KEEP_OLDEST strategy requires timestamp_column"
                    )
                winner = min(
                    group.rows,
                    key=lambda r: r.get(timestamp_column, ""),
                )
                result.append(winner)

            elif strategy in (
                DedupStrategy.INSERT_UPDATE,
                DedupStrategy.UPSERT,
            ):
                # Last occurrence wins (typically the most recent data)
                result.append(group.rows[-1])

        return result

    # ── SQL Generation ────────────────────────────────────────────────────

    def build_upsert_sql(
        self,
        table: str,
        columns: list[str],
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        *,
        dialect: str = "postgresql",
        update_columns: list[str] | None = None,
    ) -> str:
        """Generate dialect-specific upsert SQL.

        Args:
            table: Target table.
            columns: All columns being inserted.
            unique_key: The unique constraint columns.
            strategy: Dedup strategy.
            dialect: 'postgresql' or 'mysql'.
            update_columns: Columns to update on conflict (defaults to
                non-key columns).
        """
        col_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)

        if update_columns is None:
            update_columns = [c for c in columns if c not in unique_key.columns]

        if dialect == "postgresql":
            return self._build_pg_upsert(
                table, col_list, placeholders, unique_key, strategy, update_columns
            )
        elif dialect == "mysql":
            return self._build_mysql_upsert(
                table, col_list, placeholders, strategy, update_columns
            )
        else:
            raise ValueError(f"Unsupported dialect: {dialect}")

    def _build_pg_upsert(
        self,
        table: str,
        col_list: str,
        placeholders: str,
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        update_columns: list[str],
    ) -> str:
        """PostgreSQL ON CONFLICT clause."""
        conflict_cols = ", ".join(unique_key.columns)
        base = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"

        if strategy == DedupStrategy.INSERT_SKIP:
            return f"{base} ON CONFLICT ({conflict_cols}) DO NOTHING"

        if strategy in (
            DedupStrategy.INSERT_UPDATE,
            DedupStrategy.UPSERT,
            DedupStrategy.KEEP_NEWEST,
        ):
            if not update_columns:
                return f"{base} ON CONFLICT ({conflict_cols}) DO NOTHING"

            set_clause = ", ".join(
                f"{c} = EXCLUDED.{c}" for c in update_columns
            )
            return (
                f"{base} ON CONFLICT ({conflict_cols}) "
                f"DO UPDATE SET {set_clause}"
            )

        return f"{base} ON CONFLICT ({conflict_cols}) DO NOTHING"

    def _build_mysql_upsert(
        self,
        table: str,
        col_list: str,
        placeholders: str,
        strategy: DedupStrategy,
        update_columns: list[str],
    ) -> str:
        """MySQL ON DUPLICATE KEY UPDATE clause."""
        base = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"

        if strategy == DedupStrategy.INSERT_SKIP:
            return f"INSERT IGNORE INTO {table} ({col_list}) VALUES ({placeholders})"

        if strategy in (
            DedupStrategy.INSERT_UPDATE,
            DedupStrategy.UPSERT,
            DedupStrategy.KEEP_NEWEST,
        ):
            if not update_columns:
                return f"INSERT IGNORE INTO {table} ({col_list}) VALUES ({placeholders})"

            set_clause = ", ".join(
                f"{c} = VALUES({c})" for c in update_columns
            )
            return f"{base} ON DUPLICATE KEY UPDATE {set_clause}"

        return f"INSERT IGNORE INTO {table} ({col_list}) VALUES ({placeholders})"

    # ── Report Generation ─────────────────────────────────────────────────

    def generate_report(
        self,
        rows: list[dict[str, Any]],
        unique_key: UniqueKeyDef,
        strategy: DedupStrategy,
        *,
        timestamp_column: str | None = None,
    ) -> dict[str, Any]:
        """Generate a full dedup report as a dict."""
        report = self.pre_import_analysis(
            rows, unique_key, strategy, timestamp_column=timestamp_column
        )
        return report.to_dict()


# Module-level singleton
dedup_engine = DedupEngine()
