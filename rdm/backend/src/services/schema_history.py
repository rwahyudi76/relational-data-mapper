"""Schema history service.

Stores timestamped schema snapshots and enables:
    - Viewing the history of schema changes over time
    - Comparing any two snapshots (diff)
    - Restoring a schema view from a specific point in time

Snapshots are stored in Redis with a sorted-set index for chronological
ordering. For production use, this should migrate to PostgreSQL storage.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

from src.cache.redis import get_redis
from src.cache.strategy import cache_get, cache_key, cache_set
from src.errors.base import NotFoundError, ValidationError
from src.models.connection import Connection
from src.services.introspector import introspect_schema
from src.services.schema_watcher import _diff_schemas

logger = structlog.get_logger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────

SNAPSHOT_TTL = 86400 * 90  # 90 days
MAX_SNAPSHOTS_PER_CONNECTION = 100


# ── Public API ────────────────────────────────────────────────────────────


async def capture_snapshot(
    connection: Connection,
    *,
    label: str | None = None,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """Capture and store a schema snapshot for a connection.

    Args:
        connection: the target database connection
        label: optional human-readable label (e.g. "pre-migration", "v2.3")
        force_refresh: whether to bypass the introspection cache

    Returns:
        {
            "snapshot_id": "<uuid>",
            "connection_id": "<uuid>",
            "label": "<label>",
            "captured_at": "<iso>",
            "table_count": <int>,
        }
    """
    schema = await introspect_schema(connection, force_refresh=force_refresh)
    snapshot_id = str(uuid.uuid4())
    captured_at = datetime.now(timezone.utc)

    snapshot = {
        "snapshot_id": snapshot_id,
        "connection_id": str(connection.id),
        "label": label,
        "captured_at": captured_at.isoformat(),
        "table_count": len(schema.get("tables", {})),
        "schema": schema,
    }

    # Store the snapshot
    sk = _snapshot_key(connection.id, snapshot_id)
    await cache_set(sk, snapshot, ttl=SNAPSHOT_TTL)

    # Add to the chronological index (sorted set)
    await _add_to_index(connection.id, snapshot_id, captured_at)

    # Enforce max snapshot limit
    await _enforce_limit(connection.id)

    logger.info(
        "schema_snapshot_captured",
        connection_id=str(connection.id),
        snapshot_id=snapshot_id,
        table_count=snapshot["table_count"],
        label=label,
    )

    return {
        "snapshot_id": snapshot_id,
        "connection_id": str(connection.id),
        "label": label,
        "captured_at": captured_at.isoformat(),
        "table_count": snapshot["table_count"],
    }


async def list_snapshots(
    connection_id: uuid.UUID,
    *,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """List schema snapshots for a connection, newest first.

    Returns:
        {
            "items": [ { "snapshot_id": ..., "captured_at": ..., "label": ... } ],
            "total": <int>,
        }
    """
    index = await _get_index(connection_id)

    # Sort by captured_at descending
    index.sort(key=lambda x: x.get("captured_at", ""), reverse=True)

    total = len(index)
    page = index[offset : offset + limit]

    items = []
    for entry in page:
        sid = entry["snapshot_id"]
        sk = _snapshot_key(connection_id, sid)
        snapshot = await cache_get(sk)
        if snapshot:
            items.append({
                "snapshot_id": snapshot["snapshot_id"],
                "connection_id": snapshot["connection_id"],
                "label": snapshot.get("label"),
                "captured_at": snapshot["captured_at"],
                "table_count": snapshot.get("table_count", 0),
            })

    return {"items": items, "total": total}


async def get_snapshot(
    connection_id: uuid.UUID,
    snapshot_id: str,
) -> dict[str, Any]:
    """Get a specific schema snapshot by ID.

    Returns the full snapshot including the schema data.
    """
    sk = _snapshot_key(connection_id, snapshot_id)
    snapshot = await cache_get(sk)
    if snapshot is None:
        raise NotFoundError(
            f"Snapshot {snapshot_id} not found",
            code="RDM-2050",
        )
    return snapshot


async def compare_snapshots(
    connection_id: uuid.UUID,
    snapshot_id_a: str,
    snapshot_id_b: str,
) -> dict[str, Any]:
    """Compare two schema snapshots and return the diff.

    snapshot_id_a is treated as the "old" state; snapshot_id_b as the "new" state.

    Returns:
        {
            "snapshot_a": { "id": ..., "captured_at": ... },
            "snapshot_b": { "id": ..., "captured_at": ... },
            "has_changes": bool,
            "changes": [...],
            "summary": { ... },
        }
    """
    snap_a = await get_snapshot(connection_id, snapshot_id_a)
    snap_b = await get_snapshot(connection_id, snapshot_id_b)

    schema_a = snap_a.get("schema", {})
    schema_b = snap_b.get("schema", {})

    # Re-use the diff engine from schema_watcher
    # _diff_schemas expects old_snapshot to possibly have a "schema" key
    changes = _diff_schemas({"schema": schema_a}, schema_b)

    summary = _summarize(changes)

    logger.info(
        "schema_snapshots_compared",
        connection_id=str(connection_id),
        snapshot_a=snapshot_id_a,
        snapshot_b=snapshot_id_b,
        change_count=len(changes),
    )

    return {
        "snapshot_a": {
            "id": snapshot_id_a,
            "captured_at": snap_a.get("captured_at"),
            "label": snap_a.get("label"),
        },
        "snapshot_b": {
            "id": snapshot_id_b,
            "captured_at": snap_b.get("captured_at"),
            "label": snap_b.get("label"),
        },
        "has_changes": len(changes) > 0,
        "changes": changes,
        "summary": summary,
    }


async def delete_snapshot(
    connection_id: uuid.UUID,
    snapshot_id: str,
) -> bool:
    """Delete a specific snapshot."""
    from src.cache.strategy import cache_delete

    sk = _snapshot_key(connection_id, snapshot_id)
    result = await cache_delete(sk)

    if result:
        await _remove_from_index(connection_id, snapshot_id)
        logger.info(
            "schema_snapshot_deleted",
            connection_id=str(connection_id),
            snapshot_id=snapshot_id,
        )

    return result


# ── Index management (Redis-backed list) ──────────────────────────────────


def _snapshot_key(connection_id: uuid.UUID, snapshot_id: str) -> str:
    return cache_key("schema_history", str(connection_id), snapshot_id)


def _index_key(connection_id: uuid.UUID) -> str:
    return cache_key("schema_history_index", str(connection_id))


async def _get_index(connection_id: uuid.UUID) -> list[dict[str, Any]]:
    ik = _index_key(connection_id)
    data = await cache_get(ik)
    return data if isinstance(data, list) else []


async def _add_to_index(
    connection_id: uuid.UUID,
    snapshot_id: str,
    captured_at: datetime,
) -> None:
    index = await _get_index(connection_id)
    index.append({
        "snapshot_id": snapshot_id,
        "captured_at": captured_at.isoformat(),
    })
    ik = _index_key(connection_id)
    await cache_set(ik, index, ttl=SNAPSHOT_TTL)


async def _remove_from_index(
    connection_id: uuid.UUID,
    snapshot_id: str,
) -> None:
    index = await _get_index(connection_id)
    index = [e for e in index if e.get("snapshot_id") != snapshot_id]
    ik = _index_key(connection_id)
    await cache_set(ik, index, ttl=SNAPSHOT_TTL)


async def _enforce_limit(connection_id: uuid.UUID) -> None:
    """Remove oldest snapshots if we exceed the max per connection."""
    index = await _get_index(connection_id)
    if len(index) <= MAX_SNAPSHOTS_PER_CONNECTION:
        return

    index.sort(key=lambda x: x.get("captured_at", ""))
    excess = index[: len(index) - MAX_SNAPSHOTS_PER_CONNECTION]

    for entry in excess:
        await delete_snapshot(connection_id, entry["snapshot_id"])


# ── Helpers ───────────────────────────────────────────────────────────────


def _summarize(changes: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {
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
    for change in changes:
        ct = change.get("type", "")
        if ct in summary:
            summary[ct] += 1
        elif ct == "column_modified":
            summary["columns_modified"] += 1
    return summary
