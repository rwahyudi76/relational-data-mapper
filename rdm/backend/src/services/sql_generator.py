"""SQL Preview Generator — produces SQL statements from mapping config.

Generates INSERT, UPDATE, and UPSERT statements with sample data for
preview purposes. Returns SQL text with statement type annotations
and estimated execution time.

Usage:
    generator = SQLPreviewGenerator(mapping, source_data, dialect="postgresql")
    result = await generator.generate(limit=20)
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.mapping import Mapping

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class StatementType(str, Enum):
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    UPSERT = "UPSERT"


class SQLDialect(str, Enum):
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"


@dataclass
class SQLStatement:
    """A single generated SQL statement with metadata."""

    sql: str
    statement_type: StatementType
    row_number: int
    target_table: str
    affected_columns: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    syntax_hints: dict[str, str] = field(default_factory=dict)


@dataclass
class SQLPreviewResult:
    """Aggregate result of SQL preview generation."""

    statements: list[SQLStatement] = field(default_factory=list)
    total_rows_sampled: int = 0
    estimated_execution_time_ms: float = 0.0
    dialect: str = "postgresql"
    warnings: list[str] = field(default_factory=list)
    generation_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "statements": [
                {
                    "sql": s.sql,
                    "statement_type": s.statement_type.value,
                    "row_number": s.row_number,
                    "target_table": s.target_table,
                    "affected_columns": s.affected_columns,
                    "params": s.params,
                    "syntax_hints": s.syntax_hints,
                }
                for s in self.statements
            ],
            "total_rows_sampled": self.total_rows_sampled,
            "estimated_execution_time_ms": round(self.estimated_execution_time_ms, 2),
            "dialect": self.dialect,
            "warnings": self.warnings,
            "generation_time_ms": round(self.generation_time_ms, 2),
        }


# ── SQL Preview Generator ────────────────────────────────────────────────


class SQLPreviewGenerator:
    """Generates SQL preview statements from mapping configuration."""

    # Estimated time per statement in ms by type
    _TIME_ESTIMATES: dict[StatementType, float] = {
        StatementType.INSERT: 0.5,
        StatementType.UPDATE: 1.2,
        StatementType.UPSERT: 1.5,
    }

    def __init__(
        self,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        *,
        dialect: SQLDialect = SQLDialect.POSTGRESQL,
        statement_type: StatementType = StatementType.INSERT,
        unique_keys: list[str] | None = None,
    ) -> None:
        self._mapping = mapping
        self._source_data = source_data
        self._dialect = dialect
        self._statement_type = statement_type
        self._unique_keys = unique_keys or []
        self._column_mappings: dict[str, Any] = mapping.column_mappings or {}

    async def generate(self, limit: int = 20) -> SQLPreviewResult:
        """Generate SQL statements for the first N rows."""
        start = time.monotonic()
        result = SQLPreviewResult(dialect=self._dialect.value)

        rows = self._source_data[:limit]
        result.total_rows_sampled = len(rows)

        for idx, row in enumerate(rows):
            try:
                stmt = self._generate_statement(row, idx)
                result.statements.append(stmt)
            except Exception as exc:
                result.warnings.append(f"Row {idx}: {exc}")
                logger.warning("sql_generation_failed", row=idx, error=str(exc))

        # Estimate execution time for full dataset
        per_stmt = self._TIME_ESTIMATES.get(self._statement_type, 1.0)
        total_rows = len(self._source_data)
        result.estimated_execution_time_ms = total_rows * per_stmt

        result.generation_time_ms = (time.monotonic() - start) * 1000
        return result

    def _generate_statement(self, row: dict[str, Any], row_number: int) -> SQLStatement:
        """Generate a single SQL statement from a source row."""
        target_table = self._mapping.target_table
        mapped = self._map_row(row)
        columns = list(mapped.keys())
        values = mapped

        if self._statement_type == StatementType.INSERT:
            sql = self._generate_insert(target_table, columns, values)
        elif self._statement_type == StatementType.UPDATE:
            sql = self._generate_update(target_table, columns, values)
        elif self._statement_type == StatementType.UPSERT:
            sql = self._generate_upsert(target_table, columns, values)
        else:
            sql = self._generate_insert(target_table, columns, values)

        return SQLStatement(
            sql=sql,
            statement_type=self._statement_type,
            row_number=row_number,
            target_table=target_table,
            affected_columns=columns,
            params=values,
            syntax_hints=self._get_syntax_hints(sql),
        )

    def _map_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """Apply column mappings to transform source row to target columns."""
        mapped: dict[str, Any] = {}
        for target_col, mapping_config in self._column_mappings.items():
            if isinstance(mapping_config, str):
                # Simple column-to-column mapping
                source_col = mapping_config
                mapped[target_col] = row.get(source_col)
            elif isinstance(mapping_config, dict):
                source_col = mapping_config.get("source_column", "")
                default = mapping_config.get("default_value")
                value = row.get(source_col)
                mapped[target_col] = value if value is not None else default
        return mapped

    def _generate_insert(
        self,
        table: str,
        columns: list[str],
        values: dict[str, Any],
    ) -> str:
        """Generate an INSERT statement."""
        cols = ", ".join(self._quote_identifier(c) for c in columns)
        vals = ", ".join(self._format_value(values[c]) for c in columns)
        return f"INSERT INTO {self._quote_identifier(table)} ({cols}) VALUES ({vals});"

    def _generate_update(
        self,
        table: str,
        columns: list[str],
        values: dict[str, Any],
    ) -> str:
        """Generate an UPDATE statement."""
        set_clauses = ", ".join(
            f"{self._quote_identifier(c)} = {self._format_value(values[c])}"
            for c in columns
            if c not in self._unique_keys
        )
        where_clauses = " AND ".join(
            f"{self._quote_identifier(k)} = {self._format_value(values.get(k))}"
            for k in self._unique_keys
        )
        where = f" WHERE {where_clauses}" if where_clauses else ""
        return f"UPDATE {self._quote_identifier(table)} SET {set_clauses}{where};"

    def _generate_upsert(
        self,
        table: str,
        columns: list[str],
        values: dict[str, Any],
    ) -> str:
        """Generate an UPSERT (INSERT ... ON CONFLICT) statement."""
        insert_part = self._generate_insert(table, columns, values).rstrip(";")

        if self._dialect == SQLDialect.POSTGRESQL:
            conflict_cols = ", ".join(
                self._quote_identifier(k) for k in self._unique_keys
            )
            update_set = ", ".join(
                f"{self._quote_identifier(c)} = EXCLUDED.{self._quote_identifier(c)}"
                for c in columns
                if c not in self._unique_keys
            )
            return (
                f"{insert_part} "
                f"ON CONFLICT ({conflict_cols}) DO UPDATE SET {update_set};"
            )
        elif self._dialect == SQLDialect.MYSQL:
            update_set = ", ".join(
                f"{self._quote_identifier(c)} = VALUES({self._quote_identifier(c)})"
                for c in columns
                if c not in self._unique_keys
            )
            return (
                f"{insert_part} "
                f"ON DUPLICATE KEY UPDATE {update_set};"
            )
        return f"{insert_part};"

    def _quote_identifier(self, name: str) -> str:
        """Quote a SQL identifier based on dialect."""
        if self._dialect == SQLDialect.MYSQL:
            return f"`{name}`"
        return f'"{name}"'

    def _format_value(self, value: Any) -> str:
        """Format a Python value as a SQL literal."""
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, uuid.UUID):
            return f"'{value}'"
        # String — escape single quotes
        escaped = str(value).replace("'", "''")
        return f"'{escaped}'"

    def _get_syntax_hints(self, sql: str) -> dict[str, str]:
        """Return syntax highlighting hints for the SQL statement."""
        hints: dict[str, str] = {}
        keywords = [
            "INSERT INTO", "VALUES", "UPDATE", "SET", "WHERE",
            "ON CONFLICT", "DO UPDATE", "ON DUPLICATE KEY",
            "EXCLUDED", "NULL", "TRUE", "FALSE",
        ]
        for kw in keywords:
            if kw in sql.upper():
                hints[kw] = "keyword"
        return hints
