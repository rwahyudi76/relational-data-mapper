"""Incremental Import Engine — track and process only new/changed rows.

Provides:
    - Hash-based change detection for each row
    - Timestamp-based change detection
    - Version column detection
    - Only processes new + changed rows (skips unchanged)
    - Row hash stored in Redis for fast comparison

Usage:
    engine = IncrementalEngine(session, job, mapping, target_conn)
    changed_rows = await engine.detect_changes(source_data)
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.cache.redis import get_redis
from src.services.db_connector import get_target_engine

logger = structlog.get_logger(__name__)

HASH_PREFIX = "rdm:rowhash"
HASH_TTL = 604800  # 7 days


class ChangeDetectionStrategy(str, Enum):
    HASH = "hash"
    TIMESTAMP = "timestamp"
    VERSION = "version"


class RowChangeType(str, Enum):
    NEW = "new"
    MODIFIED = "modified"
    UNCHANGED = "unchanged"
    DELETED = "deleted"


class IncrementalEngine:
    """Detect and process only new or changed rows."""

    def __init__(
        self,
        job_id: uuid.UUID,
        mapping_id: uuid.UUID,
        *,
        strategy: ChangeDetectionStrategy = ChangeDetectionStrategy.HASH,
        primary_key_column: str = "id",
        timestamp_column: str | None = None,
        version_column: str | None = None,
    ) -> None:
        self._job_id = job_id
        self._mapping_id = mapping_id
        self._strategy = strategy
        self._pk_column = primary_key_column
        self._ts_column = timestamp_column
        self._version_column = version_column
        self._hash_key_prefix = f"{HASH_PREFIX}:{mapping_id}"

    async def detect_changes(
        self, source_data: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Analyze source data and classify each row as new, modified, or unchanged.

        Returns:
            Dict with keys "new", "modified", "unchanged" mapping to lists of rows.
        """
        if self._strategy == ChangeDetectionStrategy.HASH:
            return await self._detect_by_hash(source_data)
        elif self._strategy == ChangeDetectionStrategy.TIMESTAMP:
            return await self._detect_by_timestamp(source_data)
        elif self._strategy == ChangeDetectionStrategy.VERSION:
            return await self._detect_by_version(source_data)
        else:
            # Default: treat all as new
            return {"new": source_data, "modified": [], "unchanged": []}

    async def update_hashes(
        self, rows: list[dict[str, Any]]
    ) -> int:
        """Update stored hashes after successful import.

        Call this after rows have been successfully imported.
        """
        redis = await get_redis()
        pipe = redis.pipeline()

        count = 0
        for row in rows:
            pk = row.get(self._pk_column)
            if pk is None:
                continue
            row_hash = self._compute_hash(row)
            key = f"{self._hash_key_prefix}:{pk}"
            pipe.set(key, row_hash, ex=HASH_TTL)
            count += 1

        await pipe.execute()
        logger.info(
            "row_hashes_updated",
            mapping_id=str(self._mapping_id),
            count=count,
        )
        return count

    async def clear_hashes(self) -> int:
        """Clear all stored hashes for this mapping."""
        redis = await get_redis()
        pattern = f"{self._hash_key_prefix}:*"
        cursor = 0
        deleted = 0

        while True:
            cursor, keys = await redis.scan(cursor, match=pattern, count=500)
            if keys:
                await redis.delete(*keys)
                deleted += len(keys)
            if cursor == 0:
                break

        logger.info(
            "row_hashes_cleared",
            mapping_id=str(self._mapping_id),
            deleted=deleted,
        )
        return deleted

    async def get_stats(self) -> dict[str, Any]:
        """Get incremental import statistics."""
        redis = await get_redis()
        pattern = f"{self._hash_key_prefix}:*"
        cursor = 0
        count = 0

        while True:
            cursor, keys = await redis.scan(cursor, match=pattern, count=1000)
            count += len(keys)
            if cursor == 0:
                break

        return {
            "mapping_id": str(self._mapping_id),
            "strategy": self._strategy.value,
            "tracked_rows": count,
            "primary_key_column": self._pk_column,
        }

    # ── Hash-Based Detection ─────────────────────────────────────────

    async def _detect_by_hash(
        self, source_data: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Detect changes by comparing row content hashes."""
        redis = await get_redis()
        new_rows: list[dict[str, Any]] = []
        modified_rows: list[dict[str, Any]] = []
        unchanged_rows: list[dict[str, Any]] = []

        # Batch fetch existing hashes
        pk_values = [row.get(self._pk_column) for row in source_data]
        keys = [f"{self._hash_key_prefix}:{pk}" for pk in pk_values if pk is not None]

        existing_hashes: dict[str, str | None] = {}
        if keys:
            values = await redis.mget(keys)
            for key, val in zip(keys, values):
                pk = key.split(":")[-1]
                existing_hashes[pk] = val

        for row in source_data:
            pk = row.get(self._pk_column)
            if pk is None:
                new_rows.append(row)
                continue

            current_hash = self._compute_hash(row)
            stored_hash = existing_hashes.get(str(pk))

            if stored_hash is None:
                new_rows.append(row)
            elif stored_hash != current_hash:
                modified_rows.append(row)
            else:
                unchanged_rows.append(row)

        logger.info(
            "incremental_detection_hash",
            total=len(source_data),
            new=len(new_rows),
            modified=len(modified_rows),
            unchanged=len(unchanged_rows),
        )
        return {
            "new": new_rows,
            "modified": modified_rows,
            "unchanged": unchanged_rows,
        }

    # ── Timestamp-Based Detection ────────────────────────────────────

    async def _detect_by_timestamp(
        self, source_data: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Detect changes by comparing timestamp columns."""
        if not self._ts_column:
            logger.warning("no_timestamp_column_configured, treating all as new")
            return {"new": source_data, "modified": [], "unchanged": []}

        redis = await get_redis()
        last_run_key = f"{self._hash_key_prefix}:__last_run_ts"
        last_run = await redis.get(last_run_key)

        new_rows: list[dict[str, Any]] = []
        modified_rows: list[dict[str, Any]] = []
        unchanged_rows: list[dict[str, Any]] = []

        for row in source_data:
            ts_value = row.get(self._ts_column)
            if ts_value is None:
                new_rows.append(row)
                continue

            if last_run is None:
                new_rows.append(row)
            elif str(ts_value) > last_run:
                modified_rows.append(row)
            else:
                unchanged_rows.append(row)

        # Update last run timestamp
        now = datetime.now(timezone.utc).isoformat()
        await redis.set(last_run_key, now, ex=HASH_TTL)

        logger.info(
            "incremental_detection_timestamp",
            total=len(source_data),
            new=len(new_rows),
            modified=len(modified_rows),
            unchanged=len(unchanged_rows),
        )
        return {
            "new": new_rows,
            "modified": modified_rows,
            "unchanged": unchanged_rows,
        }

    # ── Version-Based Detection ──────────────────────────────────────

    async def _detect_by_version(
        self, source_data: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Detect changes by comparing version columns."""
        if not self._version_column:
            logger.warning("no_version_column_configured, treating all as new")
            return {"new": source_data, "modified": [], "unchanged": []}

        redis = await get_redis()
        new_rows: list[dict[str, Any]] = []
        modified_rows: list[dict[str, Any]] = []
        unchanged_rows: list[dict[str, Any]] = []

        for row in source_data:
            pk = row.get(self._pk_column)
            version = row.get(self._version_column)
            if pk is None:
                new_rows.append(row)
                continue

            version_key = f"{self._hash_key_prefix}:ver:{pk}"
            stored_version = await redis.get(version_key)

            if stored_version is None:
                new_rows.append(row)
            elif str(version) != stored_version:
                modified_rows.append(row)
            else:
                unchanged_rows.append(row)

        logger.info(
            "incremental_detection_version",
            total=len(source_data),
            new=len(new_rows),
            modified=len(modified_rows),
            unchanged=len(unchanged_rows),
        )
        return {
            "new": new_rows,
            "modified": modified_rows,
            "unchanged": unchanged_rows,
        }

    async def update_versions(
        self, rows: list[dict[str, Any]]
    ) -> int:
        """Update stored version numbers after successful import."""
        if not self._version_column:
            return 0

        redis = await get_redis()
        pipe = redis.pipeline()
        count = 0

        for row in rows:
            pk = row.get(self._pk_column)
            version = row.get(self._version_column)
            if pk is None or version is None:
                continue
            key = f"{self._hash_key_prefix}:ver:{pk}"
            pipe.set(key, str(version), ex=HASH_TTL)
            count += 1

        await pipe.execute()
        return count

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _compute_hash(row: dict[str, Any]) -> str:
        """Compute a deterministic hash for a row's content."""
        # Sort keys for deterministic ordering
        canonical = json.dumps(row, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]
