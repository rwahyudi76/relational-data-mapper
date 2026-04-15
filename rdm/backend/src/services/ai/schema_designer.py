"""AI Schema Designer — suggests normalized target schemas from flat data.

Given flat source data, suggests a normalized relational target schema
and generates CREATE TABLE DDL statements.

Usage:
    designer = SchemaDesigner(llm_client)
    result = await designer.suggest(source_data, source_columns)
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


class LLMClient(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str: ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class ColumnDefinition:
    """Definition of a single column in the suggested schema."""

    name: str
    data_type: str
    nullable: bool = True
    primary_key: bool = False
    unique: bool = False
    default_value: Any = None
    foreign_key: dict[str, str] | None = None  # {"table": "...", "column": "..."}
    max_length: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "name": self.name,
            "data_type": self.data_type,
            "nullable": self.nullable,
            "primary_key": self.primary_key,
        }
        if self.unique:
            result["unique"] = True
        if self.default_value is not None:
            result["default_value"] = self.default_value
        if self.foreign_key:
            result["foreign_key"] = self.foreign_key
        if self.max_length:
            result["max_length"] = self.max_length
        return result


@dataclass
class TableDefinition:
    """Definition of a single table in the suggested schema."""

    name: str
    columns: list[ColumnDefinition] = field(default_factory=list)
    description: str = ""
    ddl: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": [c.to_dict() for c in self.columns],
            "description": self.description,
            "ddl": self.ddl,
        }


@dataclass
class SchemaDesignResult:
    """Complete schema design suggestion."""

    tables: list[TableDefinition] = field(default_factory=list)
    full_ddl: str = ""
    normalization_level: str = "3NF"
    reasoning: str = ""
    processing_time_ms: float = 0.0
    method: str = "heuristic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tables": [t.to_dict() for t in self.tables],
            "full_ddl": self.full_ddl,
            "normalization_level": self.normalization_level,
            "reasoning": self.reasoning,
            "processing_time_ms": round(self.processing_time_ms, 2),
            "method": self.method,
        }


# ── Schema Designer ──────────────────────────────────────────────────────


class SchemaDesigner:
    """Suggests normalized schemas from flat source data."""

    # Type inference thresholds
    _INT_RATIO_THRESHOLD = 0.95
    _FLOAT_RATIO_THRESHOLD = 0.90
    _BOOL_RATIO_THRESHOLD = 0.95
    _MAX_ENUM_DISTINCT = 20

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def suggest(
        self,
        source_data: list[dict[str, Any]],
        *,
        table_name: str = "imported_data",
        dialect: str = "postgresql",
    ) -> SchemaDesignResult:
        """Suggest a normalized schema from flat source data."""
        start = time.monotonic()

        if self._llm:
            try:
                result = await self._suggest_with_llm(source_data, table_name, dialect)
                result.processing_time_ms = (time.monotonic() - start) * 1000
                return result
            except Exception as exc:
                logger.warning("llm_schema_design_failed", error=str(exc))

        # Heuristic fallback
        result = self._suggest_with_heuristics(source_data, table_name, dialect)
        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    async def _suggest_with_llm(
        self,
        source_data: list[dict[str, Any]],
        table_name: str,
        dialect: str,
    ) -> SchemaDesignResult:
        """Use LLM to suggest a normalized schema."""
        assert self._llm is not None

        columns = list(source_data[0].keys()) if source_data else []
        sample = json.dumps(source_data[:5], indent=2, default=str)

        prompt = f"""You are a database architect. Given this flat data, suggest a normalized relational schema.

Table name hint: {table_name}
Dialect: {dialect}
Columns: {json.dumps(columns)}

Sample data (5 rows):
{sample}

Respond with JSON:
{{
  "tables": [{{
    "name": "...",
    "columns": [{{"name": "...", "data_type": "...", "nullable": true, "primary_key": false, "foreign_key": null}}],
    "description": "..."
  }}],
  "normalization_level": "3NF",
  "reasoning": "..."
}}

Consider: normalization to 3NF, appropriate data types, foreign keys, indexes.
Generate CREATE TABLE DDL for each table.
"""
        response = await self._llm.complete(prompt, max_tokens=3000)

        text = response.strip()
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()

        data = json.loads(text)
        result = SchemaDesignResult(
            normalization_level=data.get("normalization_level", "3NF"),
            reasoning=data.get("reasoning", ""),
            method="llm",
        )

        for table_data in data.get("tables", []):
            table = TableDefinition(
                name=table_data.get("name", ""),
                description=table_data.get("description", ""),
            )
            for col_data in table_data.get("columns", []):
                table.columns.append(
                    ColumnDefinition(
                        name=col_data.get("name", ""),
                        data_type=col_data.get("data_type", "TEXT"),
                        nullable=col_data.get("nullable", True),
                        primary_key=col_data.get("primary_key", False),
                        unique=col_data.get("unique", False),
                        foreign_key=col_data.get("foreign_key"),
                    )
                )
            table.ddl = self._generate_ddl(table, dialect)
            result.tables.append(table)

        result.full_ddl = "\n\n".join(t.ddl for t in result.tables)
        return result

    def _suggest_with_heuristics(
        self,
        source_data: list[dict[str, Any]],
        table_name: str,
        dialect: str,
    ) -> SchemaDesignResult:
        """Heuristic-based schema suggestion."""
        result = SchemaDesignResult(
            normalization_level="1NF",
            method="heuristic",
            reasoning="Heuristic analysis of column data types and value distributions.",
        )

        if not source_data:
            return result

        # Infer column types
        columns = list(source_data[0].keys())
        inferred: list[ColumnDefinition] = []

        for col in columns:
            values = [row.get(col) for row in source_data if row.get(col) is not None]
            col_def = self._infer_column(col, values, len(source_data))
            inferred.append(col_def)

        # Detect potential FK candidates (columns ending with _id)
        fk_groups: dict[str, list[str]] = {}
        for col_def in inferred:
            if col_def.name.endswith("_id") and col_def.name != "id":
                ref_table = col_def.name[:-3] + "s"  # Simple pluralization
                fk_groups.setdefault(ref_table, []).append(col_def.name)
                col_def.foreign_key = {"table": ref_table, "column": "id"}

        # Create main table
        main_table = TableDefinition(
            name=table_name,
            columns=inferred,
            description=f"Main table imported from flat data ({len(columns)} columns)",
        )

        # Add auto ID if no PK detected
        has_pk = any(c.primary_key for c in inferred)
        if not has_pk:
            id_col = ColumnDefinition(
                name="id",
                data_type="UUID" if dialect == "postgresql" else "BIGINT AUTO_INCREMENT",
                nullable=False,
                primary_key=True,
            )
            main_table.columns.insert(0, id_col)

        main_table.ddl = self._generate_ddl(main_table, dialect)
        result.tables.append(main_table)

        # Create reference tables for FK groups
        for ref_table_name, fk_cols in fk_groups.items():
            ref_table = TableDefinition(
                name=ref_table_name,
                columns=[
                    ColumnDefinition(
                        name="id",
                        data_type="UUID" if dialect == "postgresql" else "BIGINT AUTO_INCREMENT",
                        nullable=False,
                        primary_key=True,
                    ),
                    ColumnDefinition(
                        name="name",
                        data_type="VARCHAR(255)",
                        nullable=False,
                    ),
                ],
                description=f"Reference table for {', '.join(fk_cols)}",
            )
            ref_table.ddl = self._generate_ddl(ref_table, dialect)
            result.tables.insert(0, ref_table)  # Refs before main

        result.full_ddl = "\n\n".join(t.ddl for t in result.tables)
        return result

    def _infer_column(
        self, name: str, values: list[Any], total_rows: int
    ) -> ColumnDefinition:
        """Infer column definition from sample values."""
        if not values:
            return ColumnDefinition(name=name, data_type="TEXT", nullable=True)

        non_null = [v for v in values if v is not None]
        null_count = total_rows - len(non_null)
        nullable = null_count > 0

        # Check if it looks like a primary key
        is_pk = name == "id" or name.endswith("_pk")

        # Check for integer type
        int_count = sum(1 for v in non_null if self._is_int(v))
        if int_count / max(len(non_null), 1) >= self._INT_RATIO_THRESHOLD:
            max_val = max((int(v) for v in non_null if self._is_int(v)), default=0)
            if max_val > 2_147_483_647:
                dtype = "BIGINT"
            else:
                dtype = "INTEGER"
            return ColumnDefinition(
                name=name, data_type=dtype, nullable=nullable, primary_key=is_pk
            )

        # Check for float type
        float_count = sum(1 for v in non_null if self._is_float(v))
        if float_count / max(len(non_null), 1) >= self._FLOAT_RATIO_THRESHOLD:
            return ColumnDefinition(
                name=name, data_type="NUMERIC(12,4)", nullable=nullable
            )

        # Check for boolean
        bool_vals = {"true", "false", "1", "0", "yes", "no", "t", "f"}
        bool_count = sum(1 for v in non_null if str(v).lower() in bool_vals)
        if bool_count / max(len(non_null), 1) >= self._BOOL_RATIO_THRESHOLD:
            return ColumnDefinition(name=name, data_type="BOOLEAN", nullable=nullable)

        # Check for date/timestamp
        date_count = sum(1 for v in non_null if self._looks_like_datetime(str(v)))
        if date_count / max(len(non_null), 1) >= 0.9:
            return ColumnDefinition(
                name=name, data_type="TIMESTAMP", nullable=nullable
            )

        # Check for UUID
        uuid_count = sum(1 for v in non_null if self._is_uuid(str(v)))
        if uuid_count / max(len(non_null), 1) >= 0.9:
            return ColumnDefinition(name=name, data_type="UUID", nullable=nullable)

        # String type — determine length
        str_values = [str(v) for v in non_null]
        max_len = max((len(s) for s in str_values), default=0)

        # Check for ENUM candidate
        distinct = set(str_values)
        if 2 <= len(distinct) <= self._MAX_ENUM_DISTINCT and len(non_null) > 10:
            return ColumnDefinition(
                name=name, data_type=f"VARCHAR({max(max_len, 50)})", nullable=nullable
            )

        if max_len > 1000:
            return ColumnDefinition(name=name, data_type="TEXT", nullable=nullable)

        varchar_len = max(max_len * 2, 50)  # 2x headroom
        varchar_len = min(varchar_len, 2048)  # Cap
        return ColumnDefinition(
            name=name,
            data_type=f"VARCHAR({varchar_len})",
            nullable=nullable,
            max_length=varchar_len,
        )

    def _generate_ddl(self, table: TableDefinition, dialect: str) -> str:
        """Generate CREATE TABLE DDL for a table definition."""
        q = '`' if dialect == "mysql" else '"'
        lines: list[str] = [f"CREATE TABLE {q}{table.name}{q} ("]

        col_lines: list[str] = []
        pk_cols: list[str] = []
        fk_lines: list[str] = []

        for col in table.columns:
            parts = [f"    {q}{col.name}{q} {col.data_type}"]
            if not col.nullable:
                parts.append("NOT NULL")
            if col.default_value is not None:
                parts.append(f"DEFAULT {col.default_value}")
            col_lines.append(" ".join(parts))

            if col.primary_key:
                pk_cols.append(col.name)

            if col.foreign_key:
                ref = col.foreign_key
                fk_lines.append(
                    f"    CONSTRAINT {q}fk_{table.name}_{col.name}{q} "
                    f"FOREIGN KEY ({q}{col.name}{q}) "
                    f"REFERENCES {q}{ref['table']}{q} ({q}{ref['column']}{q})"
                )

        # Primary key constraint
        if pk_cols:
            pk_str = ", ".join(f"{q}{c}{q}" for c in pk_cols)
            col_lines.append(f"    PRIMARY KEY ({pk_str})")

        # Foreign key constraints
        col_lines.extend(fk_lines)

        lines.append(",\n".join(col_lines))
        lines.append(");")

        return "\n".join(lines)

    @staticmethod
    def _is_int(value: Any) -> bool:
        try:
            int(str(value))
            return "." not in str(value)
        except (ValueError, TypeError):
            return False

    @staticmethod
    def _is_float(value: Any) -> bool:
        try:
            float(str(value))
            return True
        except (ValueError, TypeError):
            return False

    @staticmethod
    def _is_uuid(value: str) -> bool:
        return bool(
            re.match(
                r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
                value.lower(),
            )
        )

    @staticmethod
    def _looks_like_datetime(value: str) -> bool:
        patterns = [
            r"^\d{4}-\d{2}-\d{2}",
            r"^\d{2}/\d{2}/\d{4}",
            r"^\d{2}-\d{2}-\d{4}",
        ]
        return any(re.match(p, value.strip()) for p in patterns)
