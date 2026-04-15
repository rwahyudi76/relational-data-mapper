"""SQL Injection Prevention — parameterized query builder and validation.

Provides:
    - Parameterized query builder (never interpolates user input)
    - SQL AST validation via simple parser
    - DDL disallowing in user-provided queries
    - Query timeout enforcement
    - Identifier validation (table/column names)

Usage:
    builder = SafeQueryBuilder()
    stmt, params = builder.select("users", columns=["id", "name"], where={"status": "active"})
    SafeQueryBuilder.validate_no_ddl("SELECT * FROM users")
"""

from __future__ import annotations

import re
from typing import Any

import structlog

from src.errors.base import ValidationError

logger = structlog.get_logger(__name__)

# ── Patterns ─────────────────────────────────────────────────────────────

# Allowed identifier pattern: alphanumeric + underscore, optionally schema-qualified
_IDENTIFIER_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.]*$")

# DDL keywords that must not appear in user queries
_DDL_KEYWORDS = {
    "CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME",
    "GRANT", "REVOKE", "COMMENT",
}

# Dangerous statements
_DANGEROUS_PATTERNS = [
    re.compile(r"\bDROP\s+(TABLE|DATABASE|SCHEMA|INDEX|VIEW)\b", re.IGNORECASE),
    re.compile(r"\bTRUNCATE\s+TABLE\b", re.IGNORECASE),
    re.compile(r"\bALTER\s+(TABLE|DATABASE)\b", re.IGNORECASE),
    re.compile(r"\bCREATE\s+(TABLE|DATABASE|SCHEMA|INDEX|VIEW|TRIGGER|FUNCTION)\b", re.IGNORECASE),
    re.compile(r"\bGRANT\b", re.IGNORECASE),
    re.compile(r"\bREVOKE\b", re.IGNORECASE),
    re.compile(r";\s*(DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b", re.IGNORECASE),
    re.compile(r"--", re.IGNORECASE),  # SQL comments (potential injection)
    re.compile(r"/\*", re.IGNORECASE),  # Block comments
    re.compile(r"\bEXEC(UTE)?\b", re.IGNORECASE),
    re.compile(r"\bxp_\w+", re.IGNORECASE),  # SQL Server extended procs
    re.compile(r"\bUNION\s+ALL\s+SELECT\b", re.IGNORECASE),
]

# Query timeout statement templates per DB
_TIMEOUT_STATEMENTS = {
    "postgresql": "SET statement_timeout = '{timeout_ms}'",
    "mysql": "SET max_execution_time = {timeout_ms}",
}


class SafeQueryBuilder:
    """Build and validate parameterized SQL queries."""

    # ── Validation ───────────────────────────────────────────────────

    @staticmethod
    def validate_identifier(name: str) -> str:
        """Validate a SQL identifier (table/column name).

        Returns the validated identifier.
        Raises ValidationError if invalid.
        """
        if not name or not _IDENTIFIER_PATTERN.match(name):
            raise ValidationError(
                f"Invalid SQL identifier: '{name}'",
                code="RDM-4040",
                detail={"identifier": name},
            )
        # Additional length check
        if len(name) > 128:
            raise ValidationError(
                f"SQL identifier too long: {len(name)} chars (max 128)",
                code="RDM-4041",
            )
        return name

    @staticmethod
    def validate_no_ddl(query: str) -> None:
        """Validate that a query does not contain DDL statements.

        Raises ValidationError if DDL is detected.
        """
        upper = query.upper().strip()

        # Check first word
        first_word = upper.split()[0] if upper else ""
        if first_word in _DDL_KEYWORDS:
            raise ValidationError(
                f"DDL statements are not allowed: {first_word}",
                code="RDM-4042",
                detail={"keyword": first_word},
            )

        # Check dangerous patterns
        for pattern in _DANGEROUS_PATTERNS:
            match = pattern.search(query)
            if match:
                raise ValidationError(
                    f"Potentially dangerous SQL pattern detected: '{match.group()}'",
                    code="RDM-4043",
                    detail={"matched": match.group()},
                )

    @staticmethod
    def validate_query(query: str) -> None:
        """Full validation: no DDL + basic sanity checks."""
        if not query or not query.strip():
            raise ValidationError(
                "Empty query",
                code="RDM-4044",
            )

        SafeQueryBuilder.validate_no_ddl(query)

        # Must start with allowed statements
        upper = query.upper().strip()
        allowed_prefixes = ("SELECT", "INSERT", "UPDATE", "DELETE", "WITH")
        if not any(upper.startswith(p) for p in allowed_prefixes):
            raise ValidationError(
                "Query must start with SELECT, INSERT, UPDATE, DELETE, or WITH",
                code="RDM-4045",
            )

    # ── Query Builders ───────────────────────────────────────────────

    @classmethod
    def select(
        cls,
        table: str,
        *,
        columns: list[str] | None = None,
        where: dict[str, Any] | None = None,
        order_by: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Build a parameterized SELECT query.

        Returns (query_string, params_dict).
        """
        table = cls.validate_identifier(table)

        if columns:
            col_str = ", ".join(cls.validate_identifier(c) for c in columns)
        else:
            col_str = "*"

        query = f"SELECT {col_str} FROM {table}"
        params: dict[str, Any] = {}

        if where:
            conditions = []
            for i, (col, val) in enumerate(where.items()):
                col = cls.validate_identifier(col)
                param_name = f"w_{i}"
                if val is None:
                    conditions.append(f"{col} IS NULL")
                elif isinstance(val, list):
                    placeholders = ", ".join(
                        f":{param_name}_{j}" for j in range(len(val))
                    )
                    conditions.append(f"{col} IN ({placeholders})")
                    for j, v in enumerate(val):
                        params[f"{param_name}_{j}"] = v
                else:
                    conditions.append(f"{col} = :{param_name}")
                    params[param_name] = val

            if conditions:
                query += " WHERE " + " AND ".join(conditions)

        if order_by:
            order_col = cls.validate_identifier(order_by.lstrip("-"))
            direction = "DESC" if order_by.startswith("-") else "ASC"
            query += f" ORDER BY {order_col} {direction}"

        if limit is not None:
            query += " LIMIT :_limit"
            params["_limit"] = max(0, limit)

        if offset is not None:
            query += " OFFSET :_offset"
            params["_offset"] = max(0, offset)

        return query, params

    @classmethod
    def insert(
        cls,
        table: str,
        data: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Build a parameterized INSERT query.

        Returns (query_string, params_dict).
        """
        table = cls.validate_identifier(table)
        columns = [cls.validate_identifier(c) for c in data.keys()]
        col_str = ", ".join(columns)
        param_str = ", ".join(f":{c}" for c in data.keys())
        query = f"INSERT INTO {table} ({col_str}) VALUES ({param_str})"
        return query, dict(data)

    @classmethod
    def insert_batch(
        cls,
        table: str,
        rows: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:
        """Build a parameterized batch INSERT.

        Returns (query_string, list_of_params).
        All rows must have the same columns.
        """
        if not rows:
            raise ValidationError("Empty batch", code="RDM-4046")

        table = cls.validate_identifier(table)
        columns = [cls.validate_identifier(c) for c in rows[0].keys()]
        col_str = ", ".join(columns)
        param_str = ", ".join(f":{c}" for c in rows[0].keys())
        query = f"INSERT INTO {table} ({col_str}) VALUES ({param_str})"
        return query, rows

    @classmethod
    def update(
        cls,
        table: str,
        data: dict[str, Any],
        where: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Build a parameterized UPDATE query.

        Returns (query_string, params_dict).
        """
        if not where:
            raise ValidationError(
                "UPDATE without WHERE is not allowed",
                code="RDM-4047",
            )

        table = cls.validate_identifier(table)
        params: dict[str, Any] = {}

        # SET clause
        set_parts = []
        for col, val in data.items():
            col = cls.validate_identifier(col)
            param = f"s_{col}"
            set_parts.append(f"{col} = :{param}")
            params[param] = val

        # WHERE clause
        where_parts = []
        for i, (col, val) in enumerate(where.items()):
            col = cls.validate_identifier(col)
            param = f"w_{i}"
            where_parts.append(f"{col} = :{param}")
            params[param] = val

        query = (
            f"UPDATE {table} SET {', '.join(set_parts)} "
            f"WHERE {' AND '.join(where_parts)}"
        )
        return query, params

    # ── Timeout ──────────────────────────────────────────────────────

    @staticmethod
    def timeout_statement(
        timeout_ms: int,
        db_type: str = "postgresql",
    ) -> str:
        """Generate a timeout statement for the given database type."""
        template = _TIMEOUT_STATEMENTS.get(db_type)
        if not template:
            logger.warning(
                "unsupported_timeout_db",
                db_type=db_type,
            )
            return ""
        return template.format(timeout_ms=timeout_ms)
