"""Schema export and import service.

Export:
    - JSON format: structured schema dict (tables, columns, relationships)
    - SQL DDL format: dialect-specific CREATE TABLE statements

Import:
    - JSON format: re-creates schema from previously exported JSON
    - Validates schema structure before import
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import structlog

from src.errors.base import ValidationError
from src.models.connection import Connection, DatabaseType
from src.services.ddl_generator import (
    TableDefinition,
    ColumnDefinition,
    ForeignKeyDefinition,
    generate_create_table,
    generate_column_comments,
)
from src.services.introspector import introspect_schema

logger = structlog.get_logger(__name__)


# ── Export ────────────────────────────────────────────────────────────────


async def export_schema_json(
    connection: Connection,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Export schema as a structured JSON document.

    Returns:
        {
            "format": "json",
            "version": "1.0",
            "exported_at": "<iso>",
            "database": "<name>",
            "db_type": "<type>",
            "tables": { ... },
            "relationships": [ ... ],
            "relationship_graph": { ... },
        }
    """
    schema = await introspect_schema(connection, force_refresh=force_refresh)

    return {
        "format": "json",
        "version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "database": schema["database"],
        "db_type": schema["db_type"],
        "tables": schema["tables"],
        "relationships": schema["relationships"],
        "relationship_graph": schema["relationship_graph"],
    }


async def export_schema_sql(
    connection: Connection,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Export schema as SQL DDL statements.

    Generates CREATE TABLE statements for every table in the schema,
    using the correct dialect for the connection's database type.

    Returns:
        {
            "format": "sql",
            "version": "1.0",
            "exported_at": "<iso>",
            "database": "<name>",
            "db_type": "<type>",
            "ddl": "<full SQL>",
            "statement_count": <int>,
        }
    """
    schema = await introspect_schema(connection, force_refresh=force_refresh)
    db_type = connection.db_type

    all_statements: list[str] = []

    # Build a lookup for foreign keys by from_table
    fk_by_table: dict[str, list[dict[str, Any]]] = {}
    for rel in schema.get("relationships", []):
        fk_by_table.setdefault(rel["from_table"], []).append(rel)

    for table_name, table_info in schema.get("tables", {}).items():
        if table_info.get("type") == "view":
            continue  # Skip views — we only export base tables

        columns = []
        for col_info in table_info.get("columns", []):
            columns.append(ColumnDefinition(
                name=col_info["name"],
                data_type=col_info.get("data_type", "text"),
                length=col_info.get("max_length"),
                precision=col_info.get("numeric_precision"),
                scale=col_info.get("numeric_scale"),
                nullable=col_info.get("nullable", True),
                default=col_info.get("default"),
                primary_key=col_info["name"] in table_info.get("primary_key", []),
                comment=col_info.get("comment"),
            ))

        foreign_keys = []
        for fk_info in fk_by_table.get(table_name, []):
            foreign_keys.append(ForeignKeyDefinition(
                columns=[fk_info["from_column"]],
                ref_table=fk_info["to_table"],
                ref_columns=[fk_info["to_column"]],
                name=fk_info.get("constraint_name"),
            ))

        table_def = TableDefinition(
            name=table_name,
            columns=columns,
            foreign_keys=foreign_keys,
        )

        ddl = generate_create_table(table_def, db_type)
        all_statements.append(ddl)

        # Column comments
        comments = generate_column_comments(table_def, db_type)
        all_statements.extend(comments)

    full_ddl = "\n\n".join(all_statements)

    return {
        "format": "sql",
        "version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "database": schema["database"],
        "db_type": schema["db_type"],
        "ddl": full_ddl,
        "statement_count": len(all_statements),
    }


async def export_schema(
    connection: Connection,
    *,
    fmt: str = "json",
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Export schema in the requested format.

    Args:
        connection: target database connection
        fmt: "json" or "sql"
        force_refresh: bypass cache if True
    """
    if fmt == "json":
        return await export_schema_json(connection, force_refresh=force_refresh)
    elif fmt == "sql":
        return await export_schema_sql(connection, force_refresh=force_refresh)
    else:
        raise ValidationError(
            f"Unsupported export format: {fmt}. Use 'json' or 'sql'.",
            code="RDM-2040",
        )


# ── Import ────────────────────────────────────────────────────────────────

REQUIRED_IMPORT_FIELDS = {"tables", "db_type"}
REQUIRED_TABLE_FIELDS = {"columns"}
REQUIRED_COLUMN_FIELDS = {"name", "data_type"}


def validate_schema_import(data: dict[str, Any]) -> list[str]:
    """Validate a JSON schema document for import.

    Returns a list of validation errors (empty if valid).
    """
    errors: list[str] = []

    # Top-level fields
    for field in REQUIRED_IMPORT_FIELDS:
        if field not in data:
            errors.append(f"Missing required field: {field}")

    tables = data.get("tables")
    if not isinstance(tables, dict):
        errors.append("'tables' must be a dict mapping table names to definitions")
        return errors

    for table_name, table_info in tables.items():
        if not isinstance(table_info, dict):
            errors.append(f"Table '{table_name}' must be a dict")
            continue

        for field in REQUIRED_TABLE_FIELDS:
            if field not in table_info:
                errors.append(f"Table '{table_name}' missing field: {field}")

        columns = table_info.get("columns", [])
        if not isinstance(columns, list):
            errors.append(f"Table '{table_name}'.columns must be a list")
            continue

        for i, col in enumerate(columns):
            if not isinstance(col, dict):
                errors.append(f"Table '{table_name}' column[{i}] must be a dict")
                continue
            for field in REQUIRED_COLUMN_FIELDS:
                if field not in col:
                    errors.append(
                        f"Table '{table_name}' column[{i}] missing field: {field}"
                    )

    return errors


async def import_schema_json(
    data: dict[str, Any],
) -> dict[str, Any]:
    """Import and validate a JSON schema document.

    This stores the schema in memory for mapping purposes. It does NOT
    execute DDL against a database — use ddl_generator.execute_ddl for that.

    Returns:
        {
            "status": "imported",
            "table_count": <int>,
            "column_count": <int>,
            "relationship_count": <int>,
            "schema": { ... },
        }
    """
    # Validate
    errors = validate_schema_import(data)
    if errors:
        raise ValidationError(
            "Schema import validation failed",
            code="RDM-2041",
            detail={"errors": errors},
        )

    tables = data.get("tables", {})
    total_columns = sum(
        len(t.get("columns", []))
        for t in tables.values()
        if isinstance(t, dict)
    )
    relationships = data.get("relationships", [])

    logger.info(
        "schema_imported",
        table_count=len(tables),
        column_count=total_columns,
        relationship_count=len(relationships),
    )

    return {
        "status": "imported",
        "table_count": len(tables),
        "column_count": total_columns,
        "relationship_count": len(relationships),
        "schema": data,
    }
