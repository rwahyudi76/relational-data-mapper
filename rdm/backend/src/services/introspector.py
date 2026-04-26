"""Schema introspection engine.

Inspects a target database to extract:
    - Tables and views
    - Columns with types, nullability, defaults
    - Primary keys, unique constraints
    - Foreign keys and relationships
    - Indexes

Supports:
    - PostgreSQL (information_schema + pg_catalog)
    - MySQL / MariaDB (information_schema)
    - SQLite (sqlite_master + PRAGMA)
    - MSSQL (information_schema + sys catalog)

Results are cached in Redis with a 5-minute TTL.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from src.cache.strategy import (
    CACHE_TTLS,
    cache_delete,
    cache_get,
    cache_key,
    cache_set,
)
from src.errors.base import SchemaIntrospectionError
from src.models.connection import Connection, DatabaseType
from src.services.db_connector import get_target_engine

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncEngine

logger = structlog.get_logger(__name__)

SCHEMA_CACHE_TTL = CACHE_TTLS.get("schema", 300)  # 5 min default fallback


# ── Public API ────────────────────────────────────────────────────────────


async def introspect_schema(
    connection: Connection,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Introspect the full schema of a target database.

    Returns a dict:
        {
            "database": "<name>",
            "db_type": "<type>",
            "tables": { "<table_name>": { "columns": [...], "primary_key": [...], ... } },
            "relationships": [ { "from_table": ..., "from_column": ..., ... } ],
            "relationship_graph": { "<table>": ["<related_table>", ...] },
        }
    """
    ck = _schema_cache_key(connection.id)

    if not force_refresh:
        cached = await cache_get(ck)
        if cached is not None:
            logger.debug("schema_cache_hit", connection_id=str(connection.id))
            return cached

    logger.info(
        "schema_introspection_start",
        connection_id=str(connection.id),
        db_type=connection.db_type.value,
    )

    try:
        engine = await get_target_engine(connection)
        schema = await _dispatch_introspect(engine, connection)
    except SchemaIntrospectionError:
        raise
    except Exception as exc:
        raise SchemaIntrospectionError(
            f"Schema introspection failed: {exc}",
            detail={"db_type": connection.db_type.value},
        ) from exc

    # Cache result
    await cache_set(ck, schema, ttl=SCHEMA_CACHE_TTL)

    logger.info(
        "schema_introspection_complete",
        connection_id=str(connection.id),
        table_count=len(schema.get("tables", {})),
    )
    return schema


async def invalidate_schema_cache(connection_id: uuid.UUID) -> bool:
    """Invalidate cached schema for a connection."""
    return await cache_delete(_schema_cache_key(connection_id))


# ── Dispatcher ────────────────────────────────────────────────────────────


async def _dispatch_introspect(
    engine: AsyncEngine,
    connection: Connection,
) -> dict[str, Any]:
    """Route to the correct introspection strategy by DB type."""
    db_type = connection.db_type

    if db_type == DatabaseType.POSTGRESQL:
        return await _introspect_postgresql(engine, connection)
    elif db_type in (DatabaseType.MYSQL, DatabaseType.MARIADB):
        return await _introspect_mysql(engine, connection)
    elif db_type == DatabaseType.SQLITE:
        return await _introspect_sqlite(engine, connection)
    elif db_type == DatabaseType.MSSQL:
        return await _introspect_mssql(engine, connection)
    else:
        raise SchemaIntrospectionError(
            f"Introspection not supported for {db_type.value}",
            code="RDM-2020",
        )


# ── PostgreSQL ────────────────────────────────────────────────────────────


async def _introspect_postgresql(
    engine: AsyncEngine,
    connection: Connection,
) -> dict[str, Any]:
    """Introspect PostgreSQL using information_schema + pg_catalog."""
    tables: dict[str, Any] = {}
    relationships: list[dict[str, str]] = {}
    graph: dict[str, list[str]] = {}

    async with engine.connect() as conn:
        # ── Tables ──────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT table_name, table_type
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type IN ('BASE TABLE', 'VIEW')
            ORDER BY table_name
        """))
        for row in rows:
            table_name = row[0]
            tables[table_name] = {
                "type": "view" if row[1] == "VIEW" else "table",
                "columns": [],
                "primary_key": [],
                "indexes": [],
                "unique_constraints": [],
                "check_constraints": [],
            }
            graph[table_name] = []

        # ── Columns ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                c.table_name,
                c.column_name,
                c.ordinal_position,
                c.data_type,
                c.udt_name,
                c.character_maximum_length,
                c.numeric_precision,
                c.numeric_scale,
                c.is_nullable,
                c.column_default,
                col_description(
                    (quote_ident(c.table_schema) || '.' || quote_ident(c.table_name))::regclass,
                    c.ordinal_position
                ) AS column_comment
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
            ORDER BY c.table_name, c.ordinal_position
        """))
        for row in rows:
            table_name = row[0]
            if table_name not in tables:
                continue
            tables[table_name]["columns"].append({
                "name": row[1],
                "ordinal_position": row[2],
                "data_type": row[3],
                "udt_name": row[4],
                "max_length": row[5],
                "numeric_precision": row[6],
                "numeric_scale": row[7],
                "nullable": row[8] == "YES",
                "default": row[9],
                "comment": row[10],
            })

        # ── Primary Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                tc.table_name,
                kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
                AND tc.table_schema = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_schema = 'public'
            ORDER BY tc.table_name, kcu.ordinal_position
        """))
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["primary_key"].append(row[1])

        # ── Foreign Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                tc.table_name AS from_table,
                kcu.column_name AS from_column,
                ccu.table_name AS to_table,
                ccu.column_name AS to_column,
                tc.constraint_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
                AND tc.table_schema = kcu.table_schema
            JOIN information_schema.constraint_column_usage ccu
                ON ccu.constraint_name = tc.constraint_name
                AND ccu.table_schema = tc.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema = 'public'
        """))
        relationships = []
        for row in rows:
            fk = {
                "from_table": row[0],
                "from_column": row[1],
                "to_table": row[2],
                "to_column": row[3],
                "constraint_name": row[4],
            }
            relationships.append(fk)
            if row[0] in graph and row[2] not in graph[row[0]]:
                graph[row[0]].append(row[2])
            if row[2] in graph and row[0] not in graph[row[2]]:
                graph[row[2]].append(row[0])

        # ── Indexes ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                t.relname AS table_name,
                i.relname AS index_name,
                ix.indisunique AS is_unique,
                ix.indisprimary AS is_primary,
                array_agg(a.attname ORDER BY array_position(ix.indkey, a.attnum)) AS columns
            FROM pg_catalog.pg_index ix
            JOIN pg_catalog.pg_class t ON t.oid = ix.indrelid
            JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace
            JOIN pg_catalog.pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(ix.indkey)
            WHERE n.nspname = 'public'
            GROUP BY t.relname, i.relname, ix.indisunique, ix.indisprimary
            ORDER BY t.relname, i.relname
        """))
        for row in rows:
            table_name = row[0]
            if table_name in tables:
                tables[table_name]["indexes"].append({
                    "name": row[1],
                    "is_unique": row[2],
                    "is_primary": row[3],
                    "columns": row[4] if isinstance(row[4], list) else [row[4]],
                })

        # ── Unique Constraints ──────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                tc.table_name,
                tc.constraint_name,
                array_agg(kcu.column_name ORDER BY kcu.ordinal_position) AS columns
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
                AND tc.table_schema = kcu.table_schema
            WHERE tc.constraint_type = 'UNIQUE'
              AND tc.table_schema = 'public'
            GROUP BY tc.table_name, tc.constraint_name
        """))
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["unique_constraints"].append({
                    "name": row[1],
                    "columns": row[2] if isinstance(row[2], list) else [row[2]],
                })

    return {
        "database": connection.database_name,
        "db_type": connection.db_type.value,
        "tables": tables,
        "relationships": relationships,
        "relationship_graph": graph,
    }


# ── MySQL / MariaDB ──────────────────────────────────────────────────────


async def _introspect_mysql(
    engine: AsyncEngine,
    connection: Connection,
) -> dict[str, Any]:
    """Introspect MySQL/MariaDB using information_schema."""
    tables: dict[str, Any] = {}
    relationships: list[dict[str, str]] = []
    graph: dict[str, list[str]] = {}
    db_name = connection.database_name

    async with engine.connect() as conn:
        # ── Tables ──────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT TABLE_NAME, TABLE_TYPE
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = :db_name
            ORDER BY TABLE_NAME
        """), {"db_name": db_name})
        for row in rows:
            table_name = row[0]
            tables[table_name] = {
                "type": "view" if "VIEW" in (row[1] or "") else "table",
                "columns": [],
                "primary_key": [],
                "indexes": [],
                "unique_constraints": [],
            }
            graph[table_name] = []

        # ── Columns ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                TABLE_NAME,
                COLUMN_NAME,
                ORDINAL_POSITION,
                DATA_TYPE,
                COLUMN_TYPE,
                CHARACTER_MAXIMUM_LENGTH,
                NUMERIC_PRECISION,
                NUMERIC_SCALE,
                IS_NULLABLE,
                COLUMN_DEFAULT,
                COLUMN_COMMENT
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = :db_name
            ORDER BY TABLE_NAME, ORDINAL_POSITION
        """), {"db_name": db_name})
        for row in rows:
            table_name = row[0]
            if table_name not in tables:
                continue
            tables[table_name]["columns"].append({
                "name": row[1],
                "ordinal_position": row[2],
                "data_type": row[3],
                "column_type": row[4],
                "max_length": row[5],
                "numeric_precision": row[6],
                "numeric_scale": row[7],
                "nullable": row[8] == "YES",
                "default": row[9],
                "comment": row[10] if row[10] else None,
            })

        # ── Primary Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT TABLE_NAME, COLUMN_NAME
            FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = :db_name
              AND CONSTRAINT_NAME = 'PRIMARY'
            ORDER BY TABLE_NAME, ORDINAL_POSITION
        """), {"db_name": db_name})
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["primary_key"].append(row[1])

        # ── Foreign Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                kcu.TABLE_NAME AS from_table,
                kcu.COLUMN_NAME AS from_column,
                kcu.REFERENCED_TABLE_NAME AS to_table,
                kcu.REFERENCED_COLUMN_NAME AS to_column,
                kcu.CONSTRAINT_NAME
            FROM information_schema.KEY_COLUMN_USAGE kcu
            WHERE kcu.TABLE_SCHEMA = :db_name
              AND kcu.REFERENCED_TABLE_NAME IS NOT NULL
        """), {"db_name": db_name})
        for row in rows:
            fk = {
                "from_table": row[0],
                "from_column": row[1],
                "to_table": row[2],
                "to_column": row[3],
                "constraint_name": row[4],
            }
            relationships.append(fk)
            if row[0] in graph and row[2] not in graph[row[0]]:
                graph[row[0]].append(row[2])
            if row[2] in graph and row[0] not in graph[row[2]]:
                graph[row[2]].append(row[0])

        # ── Indexes ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                TABLE_NAME,
                INDEX_NAME,
                NON_UNIQUE,
                GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS columns
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = :db_name
            GROUP BY TABLE_NAME, INDEX_NAME, NON_UNIQUE
            ORDER BY TABLE_NAME, INDEX_NAME
        """), {"db_name": db_name})
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["indexes"].append({
                    "name": row[1],
                    "is_unique": row[2] == 0,
                    "is_primary": row[1] == "PRIMARY",
                    "columns": row[3].split(",") if row[3] else [],
                })

    return {
        "database": db_name,
        "db_type": connection.db_type.value,
        "tables": tables,
        "relationships": relationships,
        "relationship_graph": graph,
    }


# ── SQLite ────────────────────────────────────────────────────────────────


async def _introspect_sqlite(
    engine: AsyncEngine,
    connection: Connection,
) -> dict[str, Any]:
    """Introspect SQLite using sqlite_master and PRAGMA statements."""
    tables: dict[str, Any] = {}
    relationships: list[dict[str, str]] = []
    graph: dict[str, list[str]] = {}

    async with engine.connect() as conn:
        # ── Tables ──────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT name, type
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """))
        table_names = []
        for row in rows:
            table_name = row[0]
            table_names.append(table_name)
            tables[table_name] = {
                "type": row[1],
                "columns": [],
                "primary_key": [],
                "indexes": [],
                "unique_constraints": [],
            }
            graph[table_name] = []

        # ── Columns + Primary Keys + Foreign Keys (per table) ─
        for table_name in table_names:
            # Columns
            col_rows = await conn.execute(
                text(f"PRAGMA table_info('{table_name}')")
            )
            pk_columns = []
            for crow in col_rows:
                tables[table_name]["columns"].append({
                    "name": crow[1],
                    "ordinal_position": crow[0],
                    "data_type": crow[2],
                    "nullable": crow[3] == 0,
                    "default": crow[4],
                    "comment": None,
                })
                if crow[5]:  # pk flag
                    pk_columns.append(crow[1])
            tables[table_name]["primary_key"] = pk_columns

            # Foreign keys
            fk_rows = await conn.execute(
                text(f"PRAGMA foreign_key_list('{table_name}')")
            )
            for fkrow in fk_rows:
                fk = {
                    "from_table": table_name,
                    "from_column": fkrow[3],
                    "to_table": fkrow[2],
                    "to_column": fkrow[4],
                    "constraint_name": f"fk_{table_name}_{fkrow[3]}",
                }
                relationships.append(fk)
                ref_table = fkrow[2]
                if table_name in graph and ref_table not in graph[table_name]:
                    graph[table_name].append(ref_table)
                if ref_table in graph and table_name not in graph[ref_table]:
                    graph[ref_table].append(table_name)

            # Indexes
            idx_rows = await conn.execute(
                text(f"PRAGMA index_list('{table_name}')")
            )
            for irow in idx_rows:
                idx_name = irow[1]
                is_unique = irow[2] == 1
                # Get index columns
                icol_rows = await conn.execute(
                    text(f"PRAGMA index_info('{idx_name}')")
                )
                idx_columns = [icrow[2] for icrow in icol_rows]
                tables[table_name]["indexes"].append({
                    "name": idx_name,
                    "is_unique": is_unique,
                    "is_primary": False,
                    "columns": idx_columns,
                })

    return {
        "database": connection.database_name,
        "db_type": connection.db_type.value,
        "tables": tables,
        "relationships": relationships,
        "relationship_graph": graph,
    }


# ── MSSQL ─────────────────────────────────────────────────────────────────


async def _introspect_mssql(
    engine: AsyncEngine,
    connection: Connection,
) -> dict[str, Any]:
    """Introspect MSSQL using information_schema + sys catalog."""
    tables: dict[str, Any] = {}
    relationships: list[dict[str, str]] = []
    graph: dict[str, list[str]] = {}

    async with engine.connect() as conn:
        # ── Tables ──────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT TABLE_NAME, TABLE_TYPE
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo'
            ORDER BY TABLE_NAME
        """))
        for row in rows:
            table_name = row[0]
            tables[table_name] = {
                "type": "view" if "VIEW" in (row[1] or "") else "table",
                "columns": [],
                "primary_key": [],
                "indexes": [],
                "unique_constraints": [],
            }
            graph[table_name] = []

        # ── Columns ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                TABLE_NAME,
                COLUMN_NAME,
                ORDINAL_POSITION,
                DATA_TYPE,
                CHARACTER_MAXIMUM_LENGTH,
                NUMERIC_PRECISION,
                NUMERIC_SCALE,
                IS_NULLABLE,
                COLUMN_DEFAULT
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo'
            ORDER BY TABLE_NAME, ORDINAL_POSITION
        """))
        for row in rows:
            table_name = row[0]
            if table_name not in tables:
                continue
            tables[table_name]["columns"].append({
                "name": row[1],
                "ordinal_position": row[2],
                "data_type": row[3],
                "max_length": row[4],
                "numeric_precision": row[5],
                "numeric_scale": row[6],
                "nullable": row[7] == "YES",
                "default": row[8],
                "comment": None,
            })

        # ── Primary Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                tc.TABLE_NAME,
                kcu.COLUMN_NAME
            FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
            JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
            WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
              AND tc.TABLE_SCHEMA = 'dbo'
            ORDER BY tc.TABLE_NAME, kcu.ORDINAL_POSITION
        """))
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["primary_key"].append(row[1])

        # ── Foreign Keys ────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                fk.name AS constraint_name,
                tp.name AS from_table,
                cp.name AS from_column,
                tr.name AS to_table,
                cr.name AS to_column
            FROM sys.foreign_keys fk
            JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
            JOIN sys.tables tp ON fkc.parent_object_id = tp.object_id
            JOIN sys.columns cp ON fkc.parent_object_id = cp.object_id
                AND fkc.parent_column_id = cp.column_id
            JOIN sys.tables tr ON fkc.referenced_object_id = tr.object_id
            JOIN sys.columns cr ON fkc.referenced_object_id = cr.object_id
                AND fkc.referenced_column_id = cr.column_id
        """))
        for row in rows:
            fk = {
                "constraint_name": row[0],
                "from_table": row[1],
                "from_column": row[2],
                "to_table": row[3],
                "to_column": row[4],
            }
            relationships.append(fk)
            if row[1] in graph and row[3] not in graph[row[1]]:
                graph[row[1]].append(row[3])
            if row[3] in graph and row[1] not in graph[row[3]]:
                graph[row[3]].append(row[1])

        # ── Indexes ─────────────────────────────────────────
        rows = await conn.execute(text("""
            SELECT
                t.name AS table_name,
                i.name AS index_name,
                i.is_unique,
                i.is_primary_key,
                STRING_AGG(c.name, ',') WITHIN GROUP (ORDER BY ic.key_ordinal) AS columns
            FROM sys.indexes i
            JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
            JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
            JOIN sys.tables t ON i.object_id = t.object_id
            WHERE i.name IS NOT NULL
            GROUP BY t.name, i.name, i.is_unique, i.is_primary_key
            ORDER BY t.name, i.name
        """))
        for row in rows:
            if row[0] in tables:
                tables[row[0]]["indexes"].append({
                    "name": row[1],
                    "is_unique": bool(row[2]),
                    "is_primary": bool(row[3]),
                    "columns": row[4].split(",") if row[4] else [],
                })

    return {
        "database": connection.database_name,
        "db_type": connection.db_type.value,
        "tables": tables,
        "relationships": relationships,
        "relationship_graph": graph,
    }


# ── Helpers ───────────────────────────────────────────────────────────────


def _schema_cache_key(connection_id: uuid.UUID) -> str:
    """Build a Redis cache key for a connection's schema."""
    return cache_key("schema", str(connection_id))
