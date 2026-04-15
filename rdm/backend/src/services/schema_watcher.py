"""Schema change detection service.

Compares the current live schema of a target database against a cached
snapshot to detect:
    - Tables added or removed
    - Columns added, removed, or modified (type, nullability, default)
    - Indexes added or removed
    - Foreign keys added or removed

Also checks if detected changes could break existing RDM mappings.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

from src.cache.strategy import cache_get, cache_key, cache_set
from src.errors.base import SchemaIntrospectionError
from src.models.connection import Connection
from src.services.introspector import introspect_schema, invalidate_schema_cache

logger = structlog.get_logger(__name__)


# ── Public API ────────────────────────────────────────────────────────────


async def check_schema_changes(
    connection: Connection,
) -> dict[str, Any]:
    """Compare current schema against the last known snapshot.

    Returns a change report:
        {
            "has_changes": bool,
            "checked_at": "<iso>",
            "summary": { "tables_added": int, "tables_removed": int, ... },
            "changes": [ ... ],
            "breaking_changes": [ ... ],
        }
    """
    snapshot_key = _snapshot_cache_key(connection.id)
    previous_snapshot = await cache_get(snapshot_key)

    # Force a fresh introspection (bypass cache)
    await invalidate_schema_cache(connection.id)
    current_schema = await introspect_schema(connection, force_refresh=True)

    if previous_snapshot is None:
        # No previous snapshot — store current and report as baseline
        await _store_snapshot(connection.id, current_schema)
        return {
            "has_changes": False,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "message": "No previous snapshot found. Current schema stored as baseline.",
            "summary": _empty_summary(),
            "changes": [],
            "breaking_changes": [],
        }

    # Compare
    changes = _diff_schemas(previous_snapshot, current_schema)
    breaking = _identify_breaking_changes(changes)

    # Update snapshot
    await _store_snapshot(connection.id, current_schema)

    has_changes = len(changes) > 0
    summary = _summarize_changes(changes)

    logger.info(
        "schema_change_check",
        connection_id=str(connection.id),
        has_changes=has_changes,
        change_count=len(changes),
        breaking_count=len(breaking),
    )

    return {
        "has_changes": has_changes,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "changes": changes,
        "breaking_changes": breaking,
    }


# ── Snapshot storage ──────────────────────────────────────────────────────


SNAPSHOT_TTL = 86400 * 30  # 30 days


async def _store_snapshot(
    connection_id: uuid.UUID,
    schema: dict[str, Any],
) -> None:
    """Store a schema snapshot in Redis."""
    key = _snapshot_cache_key(connection_id)
    snapshot = {
        "schema": schema,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    await cache_set(key, snapshot, ttl=SNAPSHOT_TTL)


async def get_latest_snapshot(
    connection_id: uuid.UUID,
) -> dict[str, Any] | None:
    """Get the latest stored schema snapshot."""
    key = _snapshot_cache_key(connection_id)
    return await cache_get(key)


def _snapshot_cache_key(connection_id: uuid.UUID) -> str:
    return cache_key("schema_snapshot", str(connection_id))


# ── Schema diff engine ───────────────────────────────────────────────────


def _diff_schemas(
    old_snapshot: dict[str, Any],
    new_schema: dict[str, Any],
) -> list[dict[str, Any]]:
    """Compute differences between two schema snapshots."""
    changes: list[dict[str, Any]] = []

    old_schema = old_snapshot.get("schema", old_snapshot)
    old_tables = old_schema.get("tables", {})
    new_tables = new_schema.get("tables", {})

    old_table_names = set(old_tables.keys())
    new_table_names = set(new_tables.keys())

    # Tables added
    for table in sorted(new_table_names - old_table_names):
        col_count = len(new_tables[table].get("columns", []))
        changes.append({
            "type": "table_added",
            "table": table,
            "detail": f"New table with {col_count} columns",
        })

    # Tables removed
    for table in sorted(old_table_names - new_table_names):
        changes.append({
            "type": "table_removed",
            "table": table,
            "detail": "Table no longer exists",
        })

    # Tables present in both — compare columns
    for table in sorted(old_table_names & new_table_names):
        old_cols = {c["name"]: c for c in old_tables[table].get("columns", [])}
        new_cols = {c["name"]: c for c in new_tables[table].get("columns", [])}

        old_col_names = set(old_cols.keys())
        new_col_names = set(new_cols.keys())

        # Columns added
        for col in sorted(new_col_names - old_col_names):
            changes.append({
                "type": "column_added",
                "table": table,
                "column": col,
                "detail": f"Type: {new_cols[col].get('data_type', 'unknown')}",
            })

        # Columns removed
        for col in sorted(old_col_names - new_col_names):
            changes.append({
                "type": "column_removed",
                "table": table,
                "column": col,
                "detail": f"Was type: {old_cols[col].get('data_type', 'unknown')}",
            })

        # Columns modified
        for col in sorted(old_col_names & new_col_names):
            modifications = _diff_column(old_cols[col], new_cols[col])
            if modifications:
                changes.append({
                    "type": "column_modified",
                    "table": table,
                    "column": col,
                    "modifications": modifications,
                })

        # Indexes diff
        old_indexes = {i["name"]: i for i in old_tables[table].get("indexes", [])}
        new_indexes = {i["name"]: i for i in new_tables[table].get("indexes", [])}

        for idx in sorted(set(new_indexes.keys()) - set(old_indexes.keys())):
            changes.append({
                "type": "index_added",
                "table": table,
                "index": idx,
                "detail": f"Columns: {new_indexes[idx].get('columns', [])}",
            })

        for idx in sorted(set(old_indexes.keys()) - set(new_indexes.keys())):
            changes.append({
                "type": "index_removed",
                "table": table,
                "index": idx,
            })

    # Foreign key diff
    old_rels = {
        (r["from_table"], r["from_column"], r["to_table"], r["to_column"])
        for r in old_schema.get("relationships", [])
    }
    new_rels = {
        (r["from_table"], r["from_column"], r["to_table"], r["to_column"])
        for r in new_schema.get("relationships", [])
    }

    for rel in sorted(new_rels - old_rels):
        changes.append({
            "type": "fk_added",
            "from_table": rel[0],
            "from_column": rel[1],
            "to_table": rel[2],
            "to_column": rel[3],
        })

    for rel in sorted(old_rels - new_rels):
        changes.append({
            "type": "fk_removed",
            "from_table": rel[0],
            "from_column": rel[1],
            "to_table": rel[2],
            "to_column": rel[3],
        })

    return changes


def _diff_column(
    old: dict[str, Any],
    new: dict[str, Any],
) -> list[dict[str, str]]:
    """Compare two column definitions and return a list of modifications."""
    mods: list[dict[str, str]] = []

    compare_fields = ["data_type", "nullable", "default", "max_length"]
    for field in compare_fields:
        old_val = old.get(field)
        new_val = new.get(field)
        if str(old_val) != str(new_val):
            mods.append({
                "field": field,
                "old": str(old_val),
                "new": str(new_val),
            })

    return mods


# ── Breaking change detection ────────────────────────────────────────────


_BREAKING_TYPES = {
    "table_removed",
    "column_removed",
    "fk_removed",
}


def _identify_breaking_changes(
    changes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Filter changes to those that could break existing mappings."""
    breaking: list[dict[str, Any]] = []

    for change in changes:
        change_type = change.get("type", "")

        if change_type in _BREAKING_TYPES:
            breaking.append({
                **change,
                "severity": "high",
                "reason": f"{change_type} may invalidate existing mappings",
            })
        elif change_type == "column_modified":
            # Type changes are potentially breaking
            for mod in change.get("modifications", []):
                if mod["field"] == "data_type":
                    breaking.append({
                        **change,
                        "severity": "medium",
                        "reason": f"Column type changed from {mod['old']} to {mod['new']}",
                    })
                elif mod["field"] == "nullable" and mod["new"] == "False":
                    breaking.append({
                        **change,
                        "severity": "medium",
                        "reason": "Column changed from nullable to NOT NULL",
                    })

    return breaking


# ── Helpers ───────────────────────────────────────────────────────────────


def _empty_summary() -> dict[str, int]:
    return {
        "tables_added": 0,
        "tables_removed": 0,
        "columns_added": 0,
        "columns_removed": 0,
        "columns_modified": 0,
        "indexes_added": 0,
        "indexes_removed": 0,
        "fk_added": 0,
        "fk_removed": 0,
    }


def _summarize_changes(changes: list[dict[str, Any]]) -> dict[str, int]:
    summary = _empty_summary()
    for change in changes:
        ct = change.get("type", "")
        if ct in summary:
            summary[ct] += 1
        elif ct == "column_modified":
            summary["columns_modified"] += 1
    return summary
