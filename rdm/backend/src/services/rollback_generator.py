"""Rollback Plan Generator — creates DELETE statements to undo imports.

Generates rollback scripts matching inserted/updated rows. Saves
the rollback script before execution for disaster recovery.
Supports PostgreSQL and MySQL syntax.

Usage:
    generator = RollbackPlanGenerator(mapping, source_data, dialect="postgresql")
    plan = await generator.generate()
    await generator.save(plan, job_id)
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

from src.models.mapping import Mapping
from src.services.sql_generator import SQLDialect

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class RollbackStatement:
    """A single rollback SQL statement."""

    sql: str
    target_table: str
    row_number: int
    operation: str  # "DELETE", "RESTORE"
    where_clause: str = ""


@dataclass
class RollbackPlan:
    """Complete rollback plan for an import job."""

    plan_id: str = ""
    job_id: str = ""
    statements: list[RollbackStatement] = field(default_factory=list)
    total_rows: int = 0
    target_table: str = ""
    dialect: str = "postgresql"
    generated_at: str = ""
    batch_delete_sql: str = ""
    full_script: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "job_id": self.job_id,
            "total_rows": self.total_rows,
            "target_table": self.target_table,
            "dialect": self.dialect,
            "generated_at": self.generated_at,
            "statement_count": len(self.statements),
            "batch_delete_sql": self.batch_delete_sql,
            "full_script": self.full_script,
            "warnings": self.warnings,
        }


# ── Rollback Plan Generator ──────────────────────────────────────────────


class RollbackPlanGenerator:
    """Generates rollback scripts to undo an import job."""

    # Maximum number of values in a single IN clause
    _MAX_IN_CLAUSE = 1000

    def __init__(
        self,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        *,
        dialect: SQLDialect = SQLDialect.POSTGRESQL,
        primary_key_column: str = "id",
        imported_ids: list[Any] | None = None,
    ) -> None:
        self._mapping = mapping
        self._source_data = source_data
        self._dialect = dialect
        self._pk_col = primary_key_column
        self._imported_ids = imported_ids or []
        self._column_mappings: dict[str, Any] = mapping.column_mappings or {}

    async def generate(self, job_id: str = "") -> RollbackPlan:
        """Generate the complete rollback plan."""
        plan = RollbackPlan(
            plan_id=str(uuid.uuid4()),
            job_id=job_id,
            target_table=self._mapping.target_table,
            dialect=self._dialect.value,
            generated_at=datetime.now(timezone.utc).isoformat(),
            total_rows=len(self._source_data),
        )

        q = self._quote

        # Generate individual row DELETE statements
        if self._imported_ids:
            # Use actual imported IDs for precise rollback
            for idx, row_id in enumerate(self._imported_ids):
                stmt = RollbackStatement(
                    sql=f"DELETE FROM {q(plan.target_table)} WHERE {q(self._pk_col)} = {self._format_value(row_id)};",
                    target_table=plan.target_table,
                    row_number=idx,
                    operation="DELETE",
                    where_clause=f"{self._pk_col} = {self._format_value(row_id)}",
                )
                plan.statements.append(stmt)

            # Generate batch DELETE using IN clause
            plan.batch_delete_sql = self._generate_batch_delete(plan.target_table)
        else:
            # Fallback: generate DELETE based on unique key values
            unique_keys = self._get_unique_key_columns()
            if unique_keys:
                for idx, row in enumerate(self._source_data):
                    where_parts = []
                    for key in unique_keys:
                        value = self._get_mapped_value(row, key)
                        where_parts.append(
                            f"{q(key)} = {self._format_value(value)}"
                        )
                    where_clause = " AND ".join(where_parts)
                    stmt = RollbackStatement(
                        sql=f"DELETE FROM {q(plan.target_table)} WHERE {where_clause};",
                        target_table=plan.target_table,
                        row_number=idx,
                        operation="DELETE",
                        where_clause=where_clause,
                    )
                    plan.statements.append(stmt)
            else:
                plan.warnings.append(
                    "No primary key or unique columns found. "
                    "Rollback may not be precise. Consider using imported_ids."
                )

        # Build the full script
        plan.full_script = self._build_full_script(plan)

        return plan

    async def save(self, plan: RollbackPlan, storage_path: str | None = None) -> str:
        """Save the rollback plan to disk or storage.

        Returns the path where the plan was saved.
        """
        import json
        import os

        if storage_path is None:
            storage_dir = os.path.join(os.getcwd(), "rollback_plans")
            os.makedirs(storage_dir, exist_ok=True)
            storage_path = os.path.join(
                storage_dir,
                f"rollback_{plan.job_id}_{plan.plan_id}.json",
            )

        plan_data = {
            **plan.to_dict(),
            "statements": [
                {
                    "sql": s.sql,
                    "target_table": s.target_table,
                    "row_number": s.row_number,
                    "operation": s.operation,
                }
                for s in plan.statements
            ],
        }

        with open(storage_path, "w", encoding="utf-8") as f:
            json.dump(plan_data, f, indent=2, ensure_ascii=False)

        logger.info(
            "rollback_plan_saved",
            plan_id=plan.plan_id,
            job_id=plan.job_id,
            path=storage_path,
        )

        return storage_path

    def _generate_batch_delete(self, table: str) -> str:
        """Generate efficient batch DELETE using IN clause."""
        q = self._quote
        parts: list[str] = []

        # Chunk IDs to avoid oversized IN clauses
        for i in range(0, len(self._imported_ids), self._MAX_IN_CLAUSE):
            chunk = self._imported_ids[i : i + self._MAX_IN_CLAUSE]
            values = ", ".join(self._format_value(v) for v in chunk)
            parts.append(
                f"DELETE FROM {q(table)} WHERE {q(self._pk_col)} IN ({values});"
            )

        return "\n".join(parts)

    def _build_full_script(self, plan: RollbackPlan) -> str:
        """Build a complete rollback SQL script with safety headers."""
        lines: list[str] = [
            f"-- ═══════════════════════════════════════════════════════════════",
            f"-- ROLLBACK PLAN: {plan.plan_id}",
            f"-- Job ID: {plan.job_id}",
            f"-- Target table: {plan.target_table}",
            f"-- Total rows: {plan.total_rows}",
            f"-- Generated: {plan.generated_at}",
            f"-- Dialect: {plan.dialect}",
            f"-- ═══════════════════════════════════════════════════════════════",
            f"",
        ]

        if plan.warnings:
            lines.append("-- WARNINGS:")
            for w in plan.warnings:
                lines.append(f"--   {w}")
            lines.append("")

        lines.append("-- Start transaction")
        lines.append("BEGIN;")
        lines.append("")

        if plan.batch_delete_sql:
            lines.append("-- Batch DELETE (recommended for performance)")
            lines.append(plan.batch_delete_sql)
        else:
            lines.append("-- Row-by-row DELETE")
            for stmt in plan.statements:
                lines.append(f"-- Row {stmt.row_number}")
                lines.append(stmt.sql)

        lines.append("")
        lines.append("-- Verify row count before committing")
        lines.append(
            f"-- Expected deleted rows: {plan.total_rows}"
        )
        lines.append("")
        lines.append("-- COMMIT;  -- Uncomment to execute")
        lines.append("ROLLBACK;  -- Safety: rollback by default")

        return "\n".join(lines)

    def _get_unique_key_columns(self) -> list[str]:
        """Get columns that can uniquely identify rows."""
        # Check mapping for primary key configuration
        for col, config in self._column_mappings.items():
            if isinstance(config, dict):
                if config.get("primary_key") or config.get("unique"):
                    return [col]
        return []

    def _get_mapped_value(self, row: dict[str, Any], target_col: str) -> Any:
        """Get the source value for a target column."""
        mapping_config = self._column_mappings.get(target_col)
        if isinstance(mapping_config, str):
            return row.get(mapping_config)
        if isinstance(mapping_config, dict):
            return row.get(mapping_config.get("source_column", ""))
        return None

    def _quote(self, name: str) -> str:
        """Quote identifier based on dialect."""
        if self._dialect == SQLDialect.MYSQL:
            return f"`{name}`"
        return f'"{name}"'

    @staticmethod
    def _format_value(value: Any) -> str:
        """Format a value as a SQL literal."""
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            return str(value)
        escaped = str(value).replace("'", "''")
        return f"'{escaped}'"
