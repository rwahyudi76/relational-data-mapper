"""Conflict Detector — analyzes source vs target DB before execution.

Detects duplicate keys, FK violations, type mismatches, and NOT NULL
violations. Provides resolution suggestions per conflict.

Usage:
    detector = ConflictDetector(session, mapping, source_data, target_conn)
    report = await detector.detect()
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.mapping import Mapping

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class ConflictType(str, Enum):
    DUPLICATE_KEY = "duplicate_key"
    FK_VIOLATION = "fk_violation"
    TYPE_MISMATCH = "type_mismatch"
    NOT_NULL_VIOLATION = "not_null_violation"
    CHECK_VIOLATION = "check_violation"
    LENGTH_OVERFLOW = "length_overflow"
    ENUM_MISMATCH = "enum_mismatch"


class ConflictSeverity(str, Enum):
    ERROR = "error"  # Will fail on execution
    WARNING = "warning"  # Might cause issues
    INFO = "info"  # Informational only


@dataclass
class Conflict:
    """A single detected conflict."""

    conflict_type: ConflictType
    severity: ConflictSeverity
    column: str | None = None
    row_numbers: list[int] = field(default_factory=list)
    count: int = 0
    message: str = ""
    source_sample: Any = None
    target_constraint: str | None = None
    resolution: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_type": self.conflict_type.value,
            "severity": self.severity.value,
            "column": self.column,
            "row_numbers": self.row_numbers[:20],  # Cap samples
            "count": self.count,
            "message": self.message,
            "source_sample": str(self.source_sample) if self.source_sample else None,
            "target_constraint": self.target_constraint,
            "resolution": self.resolution,
        }


@dataclass
class ConflictReport:
    """Aggregate conflict detection report."""

    conflicts: list[Conflict] = field(default_factory=list)
    total_conflicts: int = 0
    blocking_conflicts: int = 0
    warning_conflicts: int = 0
    safe_to_execute: bool = True
    analysis_time_ms: float = 0.0
    rows_analyzed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflicts": [c.to_dict() for c in self.conflicts],
            "total_conflicts": self.total_conflicts,
            "blocking_conflicts": self.blocking_conflicts,
            "warning_conflicts": self.warning_conflicts,
            "safe_to_execute": self.safe_to_execute,
            "analysis_time_ms": round(self.analysis_time_ms, 2),
            "rows_analyzed": self.rows_analyzed,
        }


# ── Conflict Detector ────────────────────────────────────────────────────


class ConflictDetector:
    """Analyzes source data against target DB constraints before execution."""

    def __init__(
        self,
        session: AsyncSession,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        target_connection: Any = None,
        *,
        target_schema: dict[str, Any] | None = None,
    ) -> None:
        self._session = session
        self._mapping = mapping
        self._source_data = source_data
        self._target_conn = target_connection
        self._target_schema = target_schema or {}
        self._column_mappings: dict[str, Any] = mapping.column_mappings or {}

    async def detect(self) -> ConflictReport:
        """Run all conflict detection checks and return report."""
        start = time.monotonic()
        report = ConflictReport(rows_analyzed=len(self._source_data))

        # Run all detectors
        detectors = [
            self._detect_duplicate_keys,
            self._detect_not_null_violations,
            self._detect_type_mismatches,
            self._detect_length_overflows,
            self._detect_enum_mismatches,
            self._detect_fk_violations,
        ]

        for detector in detectors:
            try:
                conflicts = await detector()
                report.conflicts.extend(conflicts)
            except Exception as exc:
                logger.warning(
                    "conflict_detector_partial_failure",
                    detector=detector.__name__,
                    error=str(exc),
                )

        # Calculate totals
        report.total_conflicts = len(report.conflicts)
        report.blocking_conflicts = sum(
            1 for c in report.conflicts if c.severity == ConflictSeverity.ERROR
        )
        report.warning_conflicts = sum(
            1 for c in report.conflicts if c.severity == ConflictSeverity.WARNING
        )
        report.safe_to_execute = report.blocking_conflicts == 0
        report.analysis_time_ms = (time.monotonic() - start) * 1000

        return report

    async def _detect_duplicate_keys(self) -> list[Conflict]:
        """Detect duplicate primary/unique key values in source data."""
        conflicts: list[Conflict] = []
        unique_columns = self._get_unique_columns()

        for col in unique_columns:
            seen: dict[Any, list[int]] = {}
            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is not None:
                    seen.setdefault(value, []).append(idx)

            duplicates = {v: rows for v, rows in seen.items() if len(rows) > 1}
            if duplicates:
                total_dup_rows = sum(len(r) for r in duplicates.values())
                sample_value = next(iter(duplicates.keys()))
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.DUPLICATE_KEY,
                        severity=ConflictSeverity.ERROR,
                        column=col,
                        row_numbers=[r for rows in duplicates.values() for r in rows],
                        count=total_dup_rows,
                        message=(
                            f"Column '{col}' has {len(duplicates)} duplicate key "
                            f"values affecting {total_dup_rows} rows"
                        ),
                        source_sample=sample_value,
                        target_constraint="UNIQUE/PRIMARY KEY",
                        resolution=(
                            "Deduplicate source data before import. "
                            "Use dedup strategy: keep_first, keep_last, or merge."
                        ),
                    )
                )

        return conflicts

    async def _detect_not_null_violations(self) -> list[Conflict]:
        """Detect NULL values in NOT NULL target columns."""
        conflicts: list[Conflict] = []
        not_null_cols = self._get_not_null_columns()

        for col in not_null_cols:
            null_rows: list[int] = []
            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is None:
                    null_rows.append(idx)

            if null_rows:
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.NOT_NULL_VIOLATION,
                        severity=ConflictSeverity.ERROR,
                        column=col,
                        row_numbers=null_rows,
                        count=len(null_rows),
                        message=(
                            f"Column '{col}' has {len(null_rows)} NULL values "
                            f"but target column is NOT NULL"
                        ),
                        target_constraint="NOT NULL",
                        resolution=(
                            f"Set a default value for column '{col}' in the "
                            f"mapping configuration, or add a transformation "
                            f"to handle NULL values."
                        ),
                    )
                )

        return conflicts

    async def _detect_type_mismatches(self) -> list[Conflict]:
        """Detect values that don't match target column types."""
        conflicts: list[Conflict] = []
        type_map = self._get_column_types()

        for col, expected_type in type_map.items():
            mismatch_rows: list[int] = []

            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is not None and not self._is_type_compatible(value, expected_type):
                    mismatch_rows.append(idx)

            if mismatch_rows:
                sample = self._get_mapped_value(self._source_data[mismatch_rows[0]], col)
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.TYPE_MISMATCH,
                        severity=ConflictSeverity.ERROR,
                        column=col,
                        row_numbers=mismatch_rows,
                        count=len(mismatch_rows),
                        message=(
                            f"Column '{col}' has {len(mismatch_rows)} values "
                            f"incompatible with target type '{expected_type}'"
                        ),
                        source_sample=sample,
                        target_constraint=f"TYPE: {expected_type}",
                        resolution=(
                            f"Add a type conversion transformation for column "
                            f"'{col}' to cast values to '{expected_type}'."
                        ),
                    )
                )

        return conflicts

    async def _detect_length_overflows(self) -> list[Conflict]:
        """Detect string values that exceed target column max length."""
        conflicts: list[Conflict] = []
        length_map = self._get_column_max_lengths()

        for col, max_len in length_map.items():
            overflow_rows: list[int] = []

            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is not None and isinstance(value, str) and len(value) > max_len:
                    overflow_rows.append(idx)

            if overflow_rows:
                sample = self._get_mapped_value(
                    self._source_data[overflow_rows[0]], col
                )
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.LENGTH_OVERFLOW,
                        severity=ConflictSeverity.ERROR,
                        column=col,
                        row_numbers=overflow_rows,
                        count=len(overflow_rows),
                        message=(
                            f"Column '{col}' has {len(overflow_rows)} values "
                            f"exceeding max length {max_len}"
                        ),
                        source_sample=str(sample)[:50] + "..." if sample else None,
                        target_constraint=f"VARCHAR({max_len})",
                        resolution=(
                            f"Add a truncate transformation for column '{col}' "
                            f"with max_length={max_len}."
                        ),
                    )
                )

        return conflicts

    async def _detect_enum_mismatches(self) -> list[Conflict]:
        """Detect values not in target ENUM allowed set."""
        conflicts: list[Conflict] = []
        enum_map = self._get_enum_values()

        for col, allowed in enum_map.items():
            invalid_rows: list[int] = []

            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is not None and str(value) not in allowed:
                    invalid_rows.append(idx)

            if invalid_rows:
                sample = self._get_mapped_value(
                    self._source_data[invalid_rows[0]], col
                )
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.ENUM_MISMATCH,
                        severity=ConflictSeverity.ERROR,
                        column=col,
                        row_numbers=invalid_rows,
                        count=len(invalid_rows),
                        message=(
                            f"Column '{col}' has {len(invalid_rows)} values "
                            f"not in allowed ENUM set: {allowed}"
                        ),
                        source_sample=sample,
                        target_constraint=f"ENUM({', '.join(allowed)})",
                        resolution=(
                            f"Add a value mapping transformation for column "
                            f"'{col}' to map invalid values to allowed ENUM values."
                        ),
                    )
                )

        return conflicts

    async def _detect_fk_violations(self) -> list[Conflict]:
        """Detect FK values that don't exist in referenced tables."""
        conflicts: list[Conflict] = []
        fk_map = self._get_foreign_keys()

        for col, fk_info in fk_map.items():
            ref_table = fk_info.get("table", "")
            ref_col = fk_info.get("column", "")

            if not ref_table or not ref_col:
                continue

            # Collect distinct FK values from source
            fk_values: set[Any] = set()
            value_to_rows: dict[Any, list[int]] = {}
            for idx, row in enumerate(self._source_data):
                value = self._get_mapped_value(row, col)
                if value is not None:
                    fk_values.add(value)
                    value_to_rows.setdefault(value, []).append(idx)

            # Query target DB for existing values
            try:
                existing = await self._fetch_existing_fk_values(
                    ref_table, ref_col, fk_values
                )
                missing = fk_values - existing

                if missing:
                    affected_rows = [
                        r for v in missing for r in value_to_rows.get(v, [])
                    ]
                    conflicts.append(
                        Conflict(
                            conflict_type=ConflictType.FK_VIOLATION,
                            severity=ConflictSeverity.ERROR,
                            column=col,
                            row_numbers=affected_rows,
                            count=len(affected_rows),
                            message=(
                                f"Column '{col}' has {len(missing)} FK values "
                                f"not found in {ref_table}.{ref_col}"
                            ),
                            source_sample=next(iter(missing)),
                            target_constraint=f"FK -> {ref_table}.{ref_col}",
                            resolution=(
                                f"Import referenced data into {ref_table} first, "
                                f"or configure FK resolution in the mapping."
                            ),
                        )
                    )
            except Exception as exc:
                logger.warning(
                    "fk_check_failed",
                    column=col,
                    ref_table=ref_table,
                    error=str(exc),
                )

        return conflicts

    async def _fetch_existing_fk_values(
        self,
        table: str,
        column: str,
        values: set[Any],
    ) -> set[Any]:
        """Query target DB for existing FK values."""
        if not values:
            return set()

        try:
            placeholders = ", ".join(f":v{i}" for i in range(len(values)))
            params = {f"v{i}": v for i, v in enumerate(values)}
            stmt = text(
                f'SELECT DISTINCT "{column}" FROM "{table}" '
                f'WHERE "{column}" IN ({placeholders})'
            )
            result = await self._session.execute(stmt, params)
            return {row[0] for row in result.fetchall()}
        except Exception:
            return set()

    # ── Schema Helpers ────────────────────────────────────────────────

    def _get_mapped_value(self, row: dict[str, Any], target_col: str) -> Any:
        """Get the source value for a target column."""
        mapping_config = self._column_mappings.get(target_col)
        if mapping_config is None:
            return None
        if isinstance(mapping_config, str):
            return row.get(mapping_config)
        if isinstance(mapping_config, dict):
            source_col = mapping_config.get("source_column", "")
            return row.get(source_col)
        return None

    def _get_unique_columns(self) -> list[str]:
        """Get columns with UNIQUE or PRIMARY KEY constraints."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return [
            col
            for col, info in columns.items()
            if info.get("primary_key") or info.get("unique")
        ]

    def _get_not_null_columns(self) -> list[str]:
        """Get columns with NOT NULL constraints."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return [
            col
            for col, info in columns.items()
            if info.get("nullable") is False
        ]

    def _get_column_types(self) -> dict[str, str]:
        """Get target column type definitions."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return {
            col: info.get("type", "text")
            for col, info in columns.items()
            if "type" in info
        }

    def _get_column_max_lengths(self) -> dict[str, int]:
        """Get max length for string columns."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return {
            col: info["max_length"]
            for col, info in columns.items()
            if "max_length" in info
        }

    def _get_enum_values(self) -> dict[str, list[str]]:
        """Get allowed ENUM values per column."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return {
            col: info["enum_values"]
            for col, info in columns.items()
            if "enum_values" in info
        }

    def _get_foreign_keys(self) -> dict[str, dict[str, str]]:
        """Get foreign key references per column."""
        schema = self._target_schema
        columns = schema.get("columns", {})
        return {
            col: info["foreign_key"]
            for col, info in columns.items()
            if "foreign_key" in info
        }

    @staticmethod
    def _is_type_compatible(value: Any, expected_type: str) -> bool:
        """Check if a value is compatible with an expected SQL type."""
        t = expected_type.lower()

        if t in ("integer", "int", "bigint", "smallint"):
            try:
                int(value)
                return True
            except (ValueError, TypeError):
                return False

        if t in ("float", "double", "decimal", "numeric", "real"):
            try:
                float(value)
                return True
            except (ValueError, TypeError):
                return False

        if t in ("boolean", "bool"):
            return str(value).lower() in ("true", "false", "1", "0", "t", "f")

        if t in ("uuid",):
            try:
                import uuid as uuid_mod
                uuid_mod.UUID(str(value))
                return True
            except (ValueError, AttributeError):
                return False

        if t in ("date", "timestamp", "timestamptz", "datetime"):
            from datetime import datetime
            if isinstance(value, datetime):
                return True
            try:
                from datetime import date

                # Try ISO format
                datetime.fromisoformat(str(value))
                return True
            except (ValueError, TypeError):
                return False

        # text, varchar, char — anything is string-compatible
        return True
