"""DDL generator — CREATE TABLE statement builder.

Generates dialect-aware DDL for:
    - PostgreSQL
    - MySQL / MariaDB
    - SQLite
    - MSSQL

Supports:
    - Column types mapped per dialect
    - NULL / NOT NULL, DEFAULT, UNIQUE, PRIMARY KEY
    - Foreign key constraints
    - DDL preview (dry-run) before execution
    - Batch DDL execution within a transaction
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.errors.base import ValidationError
from src.models.connection import Connection, DatabaseType
from src.services.db_connector import get_target_engine

logger = structlog.get_logger(__name__)


# ── Type mapping per dialect ──────────────────────────────────────────────

# Canonical type → dialect-specific type
_TYPE_MAP: dict[str, dict[str, str]] = {
    "integer": {
        "postgresql": "INTEGER",
        "mysql": "INT",
        "sqlite": "INTEGER",
        "mssql": "INT",
    },
    "bigint": {
        "postgresql": "BIGINT",
        "mysql": "BIGINT",
        "sqlite": "INTEGER",
        "mssql": "BIGINT",
    },
    "smallint": {
        "postgresql": "SMALLINT",
        "mysql": "SMALLINT",
        "sqlite": "INTEGER",
        "mssql": "SMALLINT",
    },
    "serial": {
        "postgresql": "SERIAL",
        "mysql": "INT AUTO_INCREMENT",
        "sqlite": "INTEGER",
        "mssql": "INT IDENTITY(1,1)",
    },
    "bigserial": {
        "postgresql": "BIGSERIAL",
        "mysql": "BIGINT AUTO_INCREMENT",
        "sqlite": "INTEGER",
        "mssql": "BIGINT IDENTITY(1,1)",
    },
    "float": {
        "postgresql": "DOUBLE PRECISION",
        "mysql": "DOUBLE",
        "sqlite": "REAL",
        "mssql": "FLOAT",
    },
    "decimal": {
        "postgresql": "NUMERIC",
        "mysql": "DECIMAL",
        "sqlite": "REAL",
        "mssql": "DECIMAL",
    },
    "boolean": {
        "postgresql": "BOOLEAN",
        "mysql": "TINYINT(1)",
        "sqlite": "INTEGER",
        "mssql": "BIT",
    },
    "varchar": {
        "postgresql": "VARCHAR",
        "mysql": "VARCHAR",
        "sqlite": "TEXT",
        "mssql": "NVARCHAR",
    },
    "text": {
        "postgresql": "TEXT",
        "mysql": "TEXT",
        "sqlite": "TEXT",
        "mssql": "NVARCHAR(MAX)",
    },
    "uuid": {
        "postgresql": "UUID",
        "mysql": "CHAR(36)",
        "sqlite": "TEXT",
        "mssql": "UNIQUEIDENTIFIER",
    },
    "json": {
        "postgresql": "JSONB",
        "mysql": "JSON",
        "sqlite": "TEXT",
        "mssql": "NVARCHAR(MAX)",
    },
    "date": {
        "postgresql": "DATE",
        "mysql": "DATE",
        "sqlite": "TEXT",
        "mssql": "DATE",
    },
    "timestamp": {
        "postgresql": "TIMESTAMP WITH TIME ZONE",
        "mysql": "DATETIME",
        "sqlite": "TEXT",
        "mssql": "DATETIME2",
    },
    "time": {
        "postgresql": "TIME",
        "mysql": "TIME",
        "sqlite": "TEXT",
        "mssql": "TIME",
    },
    "bytea": {
        "postgresql": "BYTEA",
        "mysql": "BLOB",
        "sqlite": "BLOB",
        "mssql": "VARBINARY(MAX)",
    },
}


# ── Column definition schema ─────────────────────────────────────────────


class ColumnDefinition:
    """Represents a column in a CREATE TABLE statement."""

    def __init__(
        self,
        name: str,
        data_type: str,
        *,
        length: int | None = None,
        precision: int | None = None,
        scale: int | None = None,
        nullable: bool = True,
        default: str | None = None,
        primary_key: bool = False,
        unique: bool = False,
        comment: str | None = None,
    ) -> None:
        self.name = name
        self.data_type = data_type.lower()
        self.length = length
        self.precision = precision
        self.scale = scale
        self.nullable = nullable
        self.default = default
        self.primary_key = primary_key
        self.unique = unique
        self.comment = comment

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "data_type": self.data_type,
            "length": self.length,
            "precision": self.precision,
            "scale": self.scale,
            "nullable": self.nullable,
            "default": self.default,
            "primary_key": self.primary_key,
            "unique": self.unique,
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ColumnDefinition:
        return cls(
            name=data["name"],
            data_type=data["data_type"],
            length=data.get("length"),
            precision=data.get("precision"),
            scale=data.get("scale"),
            nullable=data.get("nullable", True),
            default=data.get("default"),
            primary_key=data.get("primary_key", False),
            unique=data.get("unique", False),
            comment=data.get("comment"),
        )


class ForeignKeyDefinition:
    """Represents a foreign key constraint."""

    def __init__(
        self,
        columns: list[str],
        ref_table: str,
        ref_columns: list[str],
        *,
        name: str | None = None,
        on_delete: str = "RESTRICT",
        on_update: str = "CASCADE",
    ) -> None:
        self.columns = columns
        self.ref_table = ref_table
        self.ref_columns = ref_columns
        self.name = name
        self.on_delete = on_delete.upper()
        self.on_update = on_update.upper()

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "ref_table": self.ref_table,
            "ref_columns": self.ref_columns,
            "name": self.name,
            "on_delete": self.on_delete,
            "on_update": self.on_update,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ForeignKeyDefinition:
        return cls(
            columns=data["columns"],
            ref_table=data["ref_table"],
            ref_columns=data["ref_columns"],
            name=data.get("name"),
            on_delete=data.get("on_delete", "RESTRICT"),
            on_update=data.get("on_update", "CASCADE"),
        )


class TableDefinition:
    """Represents a full CREATE TABLE statement."""

    def __init__(
        self,
        name: str,
        columns: list[ColumnDefinition],
        *,
        foreign_keys: list[ForeignKeyDefinition] | None = None,
        comment: str | None = None,
    ) -> None:
        self.name = name
        self.columns = columns
        self.foreign_keys = foreign_keys or []
        self.comment = comment

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": [c.to_dict() for c in self.columns],
            "foreign_keys": [fk.to_dict() for fk in self.foreign_keys],
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TableDefinition:
        return cls(
            name=data["name"],
            columns=[ColumnDefinition.from_dict(c) for c in data["columns"]],
            foreign_keys=[
                ForeignKeyDefinition.from_dict(fk)
                for fk in data.get("foreign_keys", [])
            ],
            comment=data.get("comment"),
        )


# ── DDL generation ────────────────────────────────────────────────────────


def _resolve_type(
    col: ColumnDefinition,
    dialect: str,
) -> str:
    """Resolve a canonical column type to its dialect-specific SQL type."""
    base_type = col.data_type.lower()
    type_variants = _TYPE_MAP.get(base_type)

    if type_variants is None:
        # Pass through unknown types as-is (user may use raw dialect types)
        raw = col.data_type.upper()
        if col.length:
            raw += f"({col.length})"
        return raw

    resolved = type_variants.get(dialect, col.data_type.upper())

    # Append length / precision
    if col.length and base_type in ("varchar",):
        resolved += f"({col.length})"
    elif col.precision and col.scale and base_type in ("decimal",):
        resolved += f"({col.precision},{col.scale})"
    elif col.precision and base_type in ("decimal",):
        resolved += f"({col.precision})"

    return resolved


def _dialect_key(db_type: DatabaseType) -> str:
    """Map DatabaseType enum to a dialect key used in _TYPE_MAP."""
    mapping = {
        DatabaseType.POSTGRESQL: "postgresql",
        DatabaseType.MYSQL: "mysql",
        DatabaseType.MARIADB: "mysql",
        DatabaseType.MSSQL: "mssql",
        DatabaseType.SQLITE: "sqlite",
    }
    key = mapping.get(db_type)
    if key is None:
        raise ValidationError(
            f"DDL generation not supported for {db_type.value}",
            code="RDM-2030",
        )
    return key


def generate_create_table(
    table: TableDefinition,
    db_type: DatabaseType,
) -> str:
    """Generate a CREATE TABLE DDL string for the given dialect."""
    dialect = _dialect_key(db_type)
    lines: list[str] = []
    pk_columns: list[str] = []

    for col in table.columns:
        parts: list[str] = [f"    {_quote_identifier(col.name, dialect)}"]
        type_str = _resolve_type(col, dialect)

        # For serial types in PG the type itself implies NOT NULL + auto-increment
        parts.append(type_str)

        if col.primary_key:
            pk_columns.append(col.name)

        if not col.nullable and col.data_type.lower() not in ("serial", "bigserial"):
            parts.append("NOT NULL")
        elif col.nullable and col.data_type.lower() not in ("serial", "bigserial"):
            parts.append("NULL")

        if col.default is not None:
            parts.append(f"DEFAULT {col.default}")

        if col.unique and not col.primary_key:
            parts.append("UNIQUE")

        lines.append(" ".join(parts))

    # Composite primary key
    if pk_columns:
        quoted_pks = ", ".join(_quote_identifier(c, dialect) for c in pk_columns)
        lines.append(f"    PRIMARY KEY ({quoted_pks})")

    # Foreign keys
    for fk in table.foreign_keys:
        fk_name = fk.name or f"fk_{table.name}_{'_'.join(fk.columns)}"
        cols = ", ".join(_quote_identifier(c, dialect) for c in fk.columns)
        ref_cols = ", ".join(_quote_identifier(c, dialect) for c in fk.ref_columns)
        ref_table = _quote_identifier(fk.ref_table, dialect)
        line = (
            f"    CONSTRAINT {_quote_identifier(fk_name, dialect)} "
            f"FOREIGN KEY ({cols}) REFERENCES {ref_table} ({ref_cols})"
        )
        if fk.on_delete != "RESTRICT":
            line += f" ON DELETE {fk.on_delete}"
        if fk.on_update != "CASCADE":
            line += f" ON UPDATE {fk.on_update}"
        lines.append(line)

    quoted_table = _quote_identifier(table.name, dialect)
    ddl = f"CREATE TABLE {quoted_table} (\n"
    ddl += ",\n".join(lines)
    ddl += "\n);"

    # Table comment (PostgreSQL)
    if table.comment and db_type == DatabaseType.POSTGRESQL:
        safe_comment = table.comment.replace("'", "''")
        ddl += f"\nCOMMENT ON TABLE {quoted_table} IS '{safe_comment}';"

    # Table comment (MySQL)
    if table.comment and db_type in (DatabaseType.MYSQL, DatabaseType.MARIADB):
        safe_comment = table.comment.replace("'", "''")
        # Replace closing ';' with COMMENT clause
        ddl = ddl.rstrip(";")
        ddl += f" COMMENT='{safe_comment}';"

    return ddl


def generate_column_comments(
    table: TableDefinition,
    db_type: DatabaseType,
) -> list[str]:
    """Generate COMMENT ON COLUMN statements for PostgreSQL, or ALTER for MySQL."""
    dialect = _dialect_key(db_type)
    statements: list[str] = []
    quoted_table = _quote_identifier(table.name, dialect)

    for col in table.columns:
        if not col.comment:
            continue
        safe_comment = col.comment.replace("'", "''")
        quoted_col = _quote_identifier(col.name, dialect)

        if db_type == DatabaseType.POSTGRESQL:
            statements.append(
                f"COMMENT ON COLUMN {quoted_table}.{quoted_col} IS '{safe_comment}';"
            )
        elif db_type in (DatabaseType.MYSQL, DatabaseType.MARIADB):
            col_type = _resolve_type(col, dialect)
            null_str = "NOT NULL" if not col.nullable else "NULL"
            statements.append(
                f"ALTER TABLE {quoted_table} MODIFY COLUMN {quoted_col} "
                f"{col_type} {null_str} COMMENT '{safe_comment}';"
            )

    return statements


def _quote_identifier(name: str, dialect: str) -> str:
    """Quote an identifier based on dialect."""
    if dialect == "mysql":
        return f"`{name}`"
    elif dialect == "mssql":
        return f"[{name}]"
    else:
        return f'"{name}"'


# ── DDL preview and execution ─────────────────────────────────────────────


def preview_ddl(
    table_def: dict[str, Any],
    db_type: DatabaseType,
) -> dict[str, Any]:
    """Generate DDL without executing — for user review.

    Args:
        table_def: dict matching TableDefinition.to_dict() schema
        db_type: target database type

    Returns:
        {"ddl": "<CREATE TABLE ...>", "column_comments": [...], "table": {...}}
    """
    table = TableDefinition.from_dict(table_def)
    ddl = generate_create_table(table, db_type)
    comments = generate_column_comments(table, db_type)

    return {
        "ddl": ddl,
        "column_comments": comments,
        "table": table.to_dict(),
    }


async def execute_ddl(
    connection: Connection,
    statements: list[str],
) -> dict[str, Any]:
    """Execute one or more DDL statements against the target database.

    Runs all statements in a single transaction. If any statement fails,
    the entire batch is rolled back.

    Returns:
        {"executed": <count>, "statements": [...]}
    """
    if not statements:
        raise ValidationError("No DDL statements provided", code="RDM-2031")

    engine = await get_target_engine(connection)
    executed: list[str] = []

    async with engine.begin() as conn:
        for stmt in statements:
            sanitized = stmt.strip()
            if not sanitized:
                continue

            logger.info(
                "ddl_executing",
                connection_id=str(connection.id),
                statement_preview=sanitized[:120],
            )
            await conn.execute(text(sanitized))
            executed.append(sanitized)

    logger.info(
        "ddl_execution_complete",
        connection_id=str(connection.id),
        count=len(executed),
    )
    return {
        "executed": len(executed),
        "statements": executed,
    }
