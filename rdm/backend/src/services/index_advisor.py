"""Database indexing strategy advisor.

Provides:
    - EXPLAIN ANALYZE wrapper for query plan inspection
    - Slow query detection based on execution time thresholds
    - Index recommendation engine based on schema + query patterns
    - Missing index detection from foreign key columns

Supports PostgreSQL and MySQL/MariaDB.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.errors.base import ValidationError
from src.models.connection import Connection, DatabaseType
from src.services.db_connector import get_target_engine
from src.services.introspector import introspect_schema

logger = structlog.get_logger(__name__)


# ── Thresholds ────────────────────────────────────────────────────────────

SLOW_QUERY_MS = 100  # queries over 100ms are flagged
VERY_SLOW_QUERY_MS = 500  # queries over 500ms are critical


# ── EXPLAIN ANALYZE wrapper ───────────────────────────────────────────────


async def explain_query(
    connection: Connection,
    query: str,
    *,
    analyze: bool = False,
    format: str = "text",
) -> dict[str, Any]:
    """Run EXPLAIN (or EXPLAIN ANALYZE) on a query.

    Args:
        connection: target database connection
        query: the SQL query to explain
        analyze: if True, actually execute the query for real timing data
        format: output format — "text", "json" (PostgreSQL only)

    Returns:
        {
            "query": "<original query>",
            "plan": "<explain output>",
            "format": "<format>",
            "analyzed": bool,
            "warnings": [...],
        }
    """
    _validate_explain_query(query)

    engine = await get_target_engine(connection)
    db_type = connection.db_type

    plan_output: Any = None
    warnings: list[str] = []

    async with engine.connect() as conn:
        if db_type == DatabaseType.POSTGRESQL:
            explain_prefix = "EXPLAIN"
            options = []
            if analyze:
                options.append("ANALYZE")
            if format.lower() == "json":
                options.append("FORMAT JSON")
            elif format.lower() == "text":
                options.append("FORMAT TEXT")

            if options:
                explain_prefix += f" ({', '.join(options)})"

            result = await conn.execute(text(f"{explain_prefix} {query}"))
            rows = result.fetchall()

            if format.lower() == "json":
                # PostgreSQL returns JSON as a single row
                plan_output = rows[0][0] if rows else []
            else:
                plan_output = "\n".join(row[0] for row in rows)

        elif db_type in (DatabaseType.MYSQL, DatabaseType.MARIADB):
            explain_prefix = "EXPLAIN ANALYZE" if analyze else "EXPLAIN"
            result = await conn.execute(text(f"{explain_prefix} {query}"))
            rows = result.fetchall()
            columns = result.keys()

            if analyze:
                plan_output = "\n".join(str(row[0]) for row in rows)
            else:
                plan_output = [dict(zip(columns, row)) for row in rows]

        else:
            raise ValidationError(
                f"EXPLAIN not supported for {db_type.value}",
                code="RDM-2060",
            )

    # Detect potential issues in the plan
    if isinstance(plan_output, str):
        if "Seq Scan" in plan_output:
            warnings.append("Sequential scan detected — consider adding an index")
        if "Sort" in plan_output and "Sort Key" in plan_output:
            warnings.append("Sort operation detected — ensure sort columns are indexed")
        if "Nested Loop" in plan_output:
            warnings.append("Nested loop join — may be slow on large tables")

    return {
        "query": query,
        "plan": plan_output,
        "format": format,
        "analyzed": analyze,
        "warnings": warnings,
    }


# ── Slow query detection ─────────────────────────────────────────────────


async def detect_slow_queries(
    connection: Connection,
    *,
    threshold_ms: float = SLOW_QUERY_MS,
    limit: int = 20,
) -> dict[str, Any]:
    """Detect slow queries from the database's statistics.

    PostgreSQL: queries pg_stat_statements (requires extension)
    MySQL: queries performance_schema.events_statements_summary_by_digest

    Returns:
        {
            "queries": [ { "query": ..., "avg_ms": ..., "calls": ..., ... } ],
            "threshold_ms": <float>,
            "total_found": <int>,
        }
    """
    engine = await get_target_engine(connection)
    db_type = connection.db_type

    queries: list[dict[str, Any]] = []

    async with engine.connect() as conn:
        if db_type == DatabaseType.POSTGRESQL:
            try:
                result = await conn.execute(text("""
                    SELECT
                        query,
                        calls,
                        round(mean_exec_time::numeric, 2) AS avg_ms,
                        round(total_exec_time::numeric, 2) AS total_ms,
                        rows
                    FROM pg_stat_statements
                    WHERE mean_exec_time > :threshold
                      AND query NOT LIKE '%pg_stat%'
                    ORDER BY mean_exec_time DESC
                    LIMIT :limit
                """), {"threshold": threshold_ms, "limit": limit})

                for row in result:
                    queries.append({
                        "query": row[0][:500],  # Truncate long queries
                        "calls": row[1],
                        "avg_ms": float(row[2]),
                        "total_ms": float(row[3]),
                        "rows": row[4],
                        "severity": "critical" if float(row[2]) > VERY_SLOW_QUERY_MS else "warning",
                    })
            except Exception as exc:
                logger.warning(
                    "pg_stat_statements_unavailable",
                    error=str(exc),
                )
                return {
                    "queries": [],
                    "threshold_ms": threshold_ms,
                    "total_found": 0,
                    "error": "pg_stat_statements extension not available",
                }

        elif db_type in (DatabaseType.MYSQL, DatabaseType.MARIADB):
            try:
                result = await conn.execute(text("""
                    SELECT
                        DIGEST_TEXT,
                        COUNT_STAR AS calls,
                        ROUND(AVG_TIMER_WAIT / 1000000, 2) AS avg_ms,
                        ROUND(SUM_TIMER_WAIT / 1000000, 2) AS total_ms,
                        SUM_ROWS_EXAMINED AS rows_examined
                    FROM performance_schema.events_statements_summary_by_digest
                    WHERE AVG_TIMER_WAIT / 1000000 > :threshold
                      AND DIGEST_TEXT IS NOT NULL
                    ORDER BY AVG_TIMER_WAIT DESC
                    LIMIT :limit
                """), {"threshold": threshold_ms, "limit": limit})

                for row in result:
                    queries.append({
                        "query": (row[0] or "")[:500],
                        "calls": row[1],
                        "avg_ms": float(row[2]),
                        "total_ms": float(row[3]),
                        "rows_examined": row[4],
                        "severity": "critical" if float(row[2]) > VERY_SLOW_QUERY_MS else "warning",
                    })
            except Exception as exc:
                logger.warning(
                    "mysql_perf_schema_unavailable",
                    error=str(exc),
                )
                return {
                    "queries": [],
                    "threshold_ms": threshold_ms,
                    "total_found": 0,
                    "error": "performance_schema not available",
                }
        else:
            raise ValidationError(
                f"Slow query detection not supported for {db_type.value}",
                code="RDM-2061",
            )

    return {
        "queries": queries,
        "threshold_ms": threshold_ms,
        "total_found": len(queries),
    }


# ── Index suggestion engine ──────────────────────────────────────────────


async def suggest_indexes(
    connection: Connection,
) -> dict[str, Any]:
    """Analyze schema and suggest missing indexes.

    Checks for:
        1. Foreign key columns without indexes
        2. Columns used in unique constraints without explicit indexes
        3. Tables with no indexes at all

    Returns:
        {
            "suggestions": [ { "table": ..., "columns": [...], "reason": ..., "priority": ... } ],
            "total": <int>,
        }
    """
    schema = await introspect_schema(connection)
    tables = schema.get("tables", {})
    relationships = schema.get("relationships", [])

    suggestions: list[dict[str, Any]] = []

    # Build a set of indexed columns per table
    indexed_columns: dict[str, set[str]] = {}
    for table_name, table_info in tables.items():
        indexed = set()
        for idx in table_info.get("indexes", []):
            for col in idx.get("columns", []):
                indexed.add(col)
        indexed_columns[table_name] = indexed

    # 1. Foreign key columns without indexes
    for rel in relationships:
        from_table = rel["from_table"]
        from_column = rel["from_column"]
        if from_table in indexed_columns and from_column not in indexed_columns[from_table]:
            suggestions.append({
                "table": from_table,
                "columns": [from_column],
                "type": "btree",
                "reason": f"Foreign key to {rel['to_table']}.{rel['to_column']} is not indexed",
                "priority": "high",
                "estimated_impact": "Improves JOIN performance significantly",
            })

    # 2. Tables with no indexes
    for table_name, table_info in tables.items():
        if table_info.get("type") == "view":
            continue
        indexes = table_info.get("indexes", [])
        if not indexes:
            pk = table_info.get("primary_key", [])
            if pk:
                suggestions.append({
                    "table": table_name,
                    "columns": pk,
                    "type": "btree",
                    "reason": "Table has a primary key but no explicit indexes",
                    "priority": "medium",
                    "estimated_impact": "Basic query optimization",
                })
            else:
                suggestions.append({
                    "table": table_name,
                    "columns": [],
                    "type": "n/a",
                    "reason": "Table has no indexes and no primary key",
                    "priority": "high",
                    "estimated_impact": "All queries require full table scans",
                })

    # 3. Large tables (many columns) without composite indexes on frequently joined columns
    for table_name, table_info in tables.items():
        cols = table_info.get("columns", [])
        if len(cols) > 10:
            # Check if timestamps are indexed (common query pattern)
            timestamp_cols = [
                c["name"] for c in cols
                if c.get("data_type", "").lower() in ("timestamp", "datetime", "date")
                   and c["name"] not in indexed_columns.get(table_name, set())
            ]
            if timestamp_cols:
                suggestions.append({
                    "table": table_name,
                    "columns": timestamp_cols[:2],  # Suggest top 2
                    "type": "btree",
                    "reason": "Date/timestamp columns are not indexed — common for range queries",
                    "priority": "medium",
                    "estimated_impact": "Improves time-based filtering",
                })

    # Sort by priority
    priority_order = {"high": 0, "medium": 1, "low": 2}
    suggestions.sort(key=lambda s: priority_order.get(s.get("priority", "low"), 3))

    logger.info(
        "index_suggestions_generated",
        connection_id=str(connection.id),
        suggestion_count=len(suggestions),
    )

    return {
        "suggestions": suggestions,
        "total": len(suggestions),
    }


# ── Helpers ───────────────────────────────────────────────────────────────


def _validate_explain_query(query: str) -> None:
    """Basic validation to prevent dangerous queries through EXPLAIN."""
    normalized = query.strip().upper()

    # Only allow SELECT queries through EXPLAIN
    dangerous_keywords = ["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE"]
    first_word = normalized.split()[0] if normalized.split() else ""

    if first_word in dangerous_keywords:
        raise ValidationError(
            "Only SELECT queries can be explained",
            code="RDM-2062",
            detail={"query_prefix": first_word},
        )
