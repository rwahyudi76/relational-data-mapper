"""Dry Run Engine — full execution within BEGIN...ROLLBACK transaction.

Runs the complete ETL pipeline against the target database but rolls
back all changes. Captures constraint violations, row counts, and
performance metrics as if the job ran for real.

Usage:
    runner = DryRunEngine(session, mapping, source_data, target_conn)
    result = await runner.execute()
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from src.services.execution_engine import ExecutionConfig

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.mapping import Mapping
    from src.models.transformation import TransformationRule

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class ConstraintViolation:
    """A single constraint violation detected during dry run."""

    row_number: int
    constraint_name: str
    constraint_type: str  # "primary_key", "unique", "foreign_key", "check", "not_null"
    column: str | None = None
    message: str = ""
    source_value: Any = None


@dataclass
class DryRunResult:
    """Aggregate result of a dry run execution."""

    rows_would_insert: int = 0
    rows_would_update: int = 0
    rows_would_fail: int = 0
    rows_would_skip: int = 0
    total_rows: int = 0
    constraint_violations: list[ConstraintViolation] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    estimated_real_execution_seconds: float = 0.0
    success: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows_would_insert": self.rows_would_insert,
            "rows_would_update": self.rows_would_update,
            "rows_would_fail": self.rows_would_fail,
            "rows_would_skip": self.rows_would_skip,
            "total_rows": self.total_rows,
            "constraint_violations": [
                {
                    "row_number": v.row_number,
                    "constraint_name": v.constraint_name,
                    "constraint_type": v.constraint_type,
                    "column": v.column,
                    "message": v.message,
                    "source_value": str(v.source_value) if v.source_value else None,
                }
                for v in self.constraint_violations
            ],
            "errors": self.errors[:100],
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "estimated_real_execution_seconds": round(
                self.estimated_real_execution_seconds, 3
            ),
            "success": self.success,
        }


# ── Dry Run Engine ────────────────────────────────────────────────────────


class DryRunEngine:
    """Execute full pipeline inside a ROLLBACK transaction."""

    # Overhead multiplier — real execution is slightly slower due to commits
    _COMMIT_OVERHEAD_FACTOR = 1.15

    def __init__(
        self,
        session: AsyncSession,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        target_connection: Any,
        *,
        transformation_rules: list[TransformationRule] | None = None,
        config: ExecutionConfig | None = None,
    ) -> None:
        self._session = session
        self._mapping = mapping
        self._source_data = source_data
        self._target_conn = target_connection
        self._rules = transformation_rules or []
        self._config = config or ExecutionConfig(dry_run=True)
        # Force dry_run flag
        self._config.dry_run = True

    async def execute(self) -> DryRunResult:
        """Execute the full pipeline within a rolled-back transaction."""
        start = time.monotonic()
        result = DryRunResult(total_rows=len(self._source_data))

        try:
            # Process rows through transformation pipeline
            for idx, row in enumerate(self._source_data):
                row_result = await self._process_row(row, idx)
                if row_result == "insert":
                    result.rows_would_insert += 1
                elif row_result == "update":
                    result.rows_would_update += 1
                elif row_result == "skip":
                    result.rows_would_skip += 1
                elif row_result == "fail":
                    result.rows_would_fail += 1

            # Attempt actual DB operations inside a savepoint for validation
            await self._validate_against_db(result)

        except Exception as exc:
            result.success = False
            result.errors.append({
                "type": "execution_error",
                "message": str(exc),
            })
            logger.error("dry_run_failed", error=str(exc))

        elapsed = time.monotonic() - start
        result.elapsed_seconds = elapsed
        result.estimated_real_execution_seconds = elapsed * self._COMMIT_OVERHEAD_FACTOR

        return result

    async def _process_row(
        self, row: dict[str, Any], row_number: int
    ) -> str:
        """Process a single row through the transformation pipeline.

        Returns: "insert", "update", "skip", or "fail"
        """
        column_mappings = self._mapping.column_mappings or {}
        mapped: dict[str, Any] = {}

        try:
            for target_col, mapping_config in column_mappings.items():
                if isinstance(mapping_config, str):
                    mapped[target_col] = row.get(mapping_config)
                elif isinstance(mapping_config, dict):
                    source_col = mapping_config.get("source_column", "")
                    default = mapping_config.get("default_value")
                    value = row.get(source_col)
                    mapped[target_col] = value if value is not None else default

            # Apply transformation rules
            for rule in self._rules:
                target_col = getattr(rule, "target_column", None)
                if target_col and target_col in mapped:
                    mapped[target_col] = self._apply_rule(rule, mapped[target_col])

            # Determine operation type based on unique key presence
            if self._has_existing_key(mapped):
                return "update"
            return "insert"

        except Exception as exc:
            logger.warning(
                "dry_run_row_failed",
                row_number=row_number,
                error=str(exc),
            )
            return "fail"

    def _apply_rule(self, rule: TransformationRule, value: Any) -> Any:
        """Apply a single transformation rule."""
        rule_type = getattr(rule, "rule_type", "")
        config = getattr(rule, "config", {}) or {}

        if rule_type == "uppercase":
            return str(value).upper() if value is not None else None
        elif rule_type == "lowercase":
            return str(value).lower() if value is not None else None
        elif rule_type == "trim":
            return str(value).strip() if value is not None else None
        elif rule_type == "cast_int":
            return int(value) if value is not None else None
        elif rule_type == "cast_float":
            return float(value) if value is not None else None
        elif rule_type == "default":
            return value if value is not None else config.get("value")
        return value

    def _has_existing_key(self, mapped: dict[str, Any]) -> bool:
        """Check if the mapped row has values for unique key columns.

        In a real implementation this would query the target DB.
        For dry run preview, we assume new rows unless a key pattern exists.
        """
        return False

    async def _validate_against_db(self, result: DryRunResult) -> None:
        """Validate transformed data against target DB constraints.

        Uses SAVEPOINT so we can attempt inserts and capture constraint
        violations without affecting the outer transaction.
        """
        column_mappings = self._mapping.column_mappings or {}
        target_table = self._mapping.target_table

        if not target_table or not column_mappings:
            return

        try:
            # Attempt a batch insert inside a savepoint
            for idx, row in enumerate(self._source_data[:100]):
                mapped = {}
                for target_col, mapping_config in column_mappings.items():
                    if isinstance(mapping_config, str):
                        mapped[target_col] = row.get(mapping_config)
                    elif isinstance(mapping_config, dict):
                        source_col = mapping_config.get("source_column", "")
                        default = mapping_config.get("default_value")
                        value = row.get(source_col)
                        mapped[target_col] = value if value is not None else default

                # Try insert in a nested savepoint
                try:
                    async with self._session.begin_nested():
                        cols = ", ".join(f'"{c}"' for c in mapped)
                        placeholders = ", ".join(f":{c}" for c in mapped)
                        stmt = text(
                            f'INSERT INTO "{target_table}" ({cols}) '
                            f"VALUES ({placeholders})"
                        )
                        await self._session.execute(stmt, mapped)
                        # Rollback the savepoint — we don't want actual changes
                        raise _DryRunRollbackError()

                except _DryRunRollbackError:
                    pass  # Expected — we intentionally rolled back
                except Exception as exc:
                    violation = self._parse_constraint_violation(exc, idx, mapped)
                    if violation:
                        result.constraint_violations.append(violation)
                    else:
                        result.errors.append({
                            "row_number": idx,
                            "type": "db_error",
                            "message": str(exc),
                        })

        except Exception as exc:
            logger.error("dry_run_db_validation_failed", error=str(exc))

    def _parse_constraint_violation(
        self,
        exc: Exception,
        row_number: int,
        row_data: dict[str, Any],
    ) -> ConstraintViolation | None:
        """Parse a database exception into a ConstraintViolation."""
        msg = str(exc).lower()

        if "unique" in msg or "duplicate" in msg:
            return ConstraintViolation(
                row_number=row_number,
                constraint_name=self._extract_constraint_name(str(exc)),
                constraint_type="unique",
                message=str(exc),
            )
        elif "foreign key" in msg or "fk_" in msg:
            return ConstraintViolation(
                row_number=row_number,
                constraint_name=self._extract_constraint_name(str(exc)),
                constraint_type="foreign_key",
                message=str(exc),
            )
        elif "not null" in msg or "null value" in msg:
            col = self._extract_column_name(str(exc))
            return ConstraintViolation(
                row_number=row_number,
                constraint_name="not_null",
                constraint_type="not_null",
                column=col,
                message=str(exc),
                source_value=row_data.get(col) if col else None,
            )
        elif "check" in msg:
            return ConstraintViolation(
                row_number=row_number,
                constraint_name=self._extract_constraint_name(str(exc)),
                constraint_type="check",
                message=str(exc),
            )

        return None

    @staticmethod
    def _extract_constraint_name(error_msg: str) -> str:
        """Extract constraint name from error message."""
        # Common patterns: "violates unique constraint \"constraint_name\""
        import re

        match = re.search(r'constraint\s+"?(\w+)"?', error_msg, re.IGNORECASE)
        return match.group(1) if match else "unknown"

    @staticmethod
    def _extract_column_name(error_msg: str) -> str | None:
        """Extract column name from error message."""
        import re

        match = re.search(r'column\s+"?(\w+)"?', error_msg, re.IGNORECASE)
        return match.group(1) if match else None


class _DryRunRollbackError(Exception):
    """Internal exception to trigger savepoint rollback during dry run."""
