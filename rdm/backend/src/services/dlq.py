"""Dead Letter Queue — handle permanently failed tasks.

Provides:
    - Store tasks that exhausted all retries
    - Inspect DLQ entries
    - Replay (re-enqueue) individual entries or all
    - Discard entries
    - DLQ storage in Redis with configurable TTL

Usage:
    dlq = DeadLetterQueue()
    await dlq.push(task_id, job_id, error, payload)
    entries = await dlq.list_entries()
    await dlq.replay(entry_id)
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog

from src.cache.redis import get_redis

logger = structlog.get_logger(__name__)

DLQ_PREFIX = "rdm:dlq"
DLQ_TTL = 604800  # 7 days


class DeadLetterQueue:
    """Manages permanently failed tasks in a dead letter queue."""

    def __init__(self, namespace: str = "default") -> None:
        self._namespace = namespace
        self._list_key = f"{DLQ_PREFIX}:{namespace}:list"
        self._entry_prefix = f"{DLQ_PREFIX}:{namespace}:entry"

    async def push(
        self,
        task_id: str,
        job_id: str,
        error: str,
        payload: dict[str, Any] | None = None,
        *,
        max_retries_reached: int = 3,
        original_queue: str = "migration",
    ) -> str:
        """Push a failed task to the DLQ.

        Returns the DLQ entry ID.
        """
        entry_id = str(uuid.uuid4())
        entry = {
            "entry_id": entry_id,
            "task_id": task_id,
            "job_id": job_id,
            "error": error[:2000],
            "payload": payload or {},
            "max_retries_reached": max_retries_reached,
            "original_queue": original_queue,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "pending",  # pending, replayed, discarded
        }

        redis = await get_redis()
        entry_key = f"{self._entry_prefix}:{entry_id}"

        # Store entry data
        await redis.set(entry_key, json.dumps(entry, default=str), ex=DLQ_TTL)

        # Add to list
        await redis.lpush(self._list_key, entry_id)
        await redis.expire(self._list_key, DLQ_TTL)

        logger.info(
            "dlq_entry_created",
            entry_id=entry_id,
            task_id=task_id,
            job_id=job_id,
            error=error[:100],
        )
        return entry_id

    async def get_entry(self, entry_id: str) -> dict[str, Any] | None:
        """Get a single DLQ entry by ID."""
        redis = await get_redis()
        entry_key = f"{self._entry_prefix}:{entry_id}"
        data = await redis.get(entry_key)
        if data is None:
            return None
        return json.loads(data)

    async def list_entries(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List DLQ entries with pagination.

        Args:
            limit: Max entries to return.
            offset: Offset for pagination.
            status: Filter by status (pending, replayed, discarded).

        Returns:
            List of entry dicts.
        """
        redis = await get_redis()
        entry_ids = await redis.lrange(self._list_key, offset, offset + limit - 1)

        entries = []
        for entry_id in entry_ids:
            entry = await self.get_entry(entry_id)
            if entry is None:
                continue
            if status and entry.get("status") != status:
                continue
            entries.append(entry)

        return entries

    async def count(self) -> int:
        """Get total number of entries in the DLQ."""
        redis = await get_redis()
        return await redis.llen(self._list_key)

    async def replay(self, entry_id: str) -> dict[str, Any]:
        """Replay a DLQ entry by re-enqueuing the task.

        Returns the updated entry dict.
        """
        entry = await self.get_entry(entry_id)
        if entry is None:
            raise ValueError(f"DLQ entry {entry_id} not found")

        if entry.get("status") == "replayed":
            raise ValueError(f"DLQ entry {entry_id} already replayed")

        # Re-enqueue the task
        from src.tasks.etl_task import run_etl_job

        job_id = entry["job_id"]
        payload = entry.get("payload", {})
        task = run_etl_job.delay(job_id, payload.get("config_overrides"))

        # Update entry status
        entry["status"] = "replayed"
        entry["replayed_at"] = datetime.now(timezone.utc).isoformat()
        entry["replay_task_id"] = task.id

        redis = await get_redis()
        entry_key = f"{self._entry_prefix}:{entry_id}"
        await redis.set(entry_key, json.dumps(entry, default=str), ex=DLQ_TTL)

        logger.info(
            "dlq_entry_replayed",
            entry_id=entry_id,
            job_id=job_id,
            new_task_id=task.id,
        )
        return entry

    async def replay_all(self) -> int:
        """Replay all pending entries. Returns count replayed."""
        entries = await self.list_entries(limit=1000, status="pending")
        replayed = 0
        for entry in entries:
            try:
                await self.replay(entry["entry_id"])
                replayed += 1
            except Exception as exc:
                logger.warning(
                    "dlq_replay_failed",
                    entry_id=entry["entry_id"],
                    error=str(exc),
                )
        return replayed

    async def discard(self, entry_id: str) -> dict[str, Any]:
        """Discard a DLQ entry (mark as discarded, do not replay)."""
        entry = await self.get_entry(entry_id)
        if entry is None:
            raise ValueError(f"DLQ entry {entry_id} not found")

        entry["status"] = "discarded"
        entry["discarded_at"] = datetime.now(timezone.utc).isoformat()

        redis = await get_redis()
        entry_key = f"{self._entry_prefix}:{entry_id}"
        await redis.set(entry_key, json.dumps(entry, default=str), ex=DLQ_TTL)

        logger.info("dlq_entry_discarded", entry_id=entry_id)
        return entry

    async def purge(self) -> int:
        """Purge all entries from the DLQ. Returns count purged."""
        redis = await get_redis()

        # Get all entry IDs
        entry_ids = await redis.lrange(self._list_key, 0, -1)

        # Delete all entries
        if entry_ids:
            entry_keys = [f"{self._entry_prefix}:{eid}" for eid in entry_ids]
            await redis.delete(*entry_keys)

        # Delete the list
        await redis.delete(self._list_key)

        count = len(entry_ids)
        logger.info("dlq_purged", count=count, namespace=self._namespace)
        return count

    async def stats(self) -> dict[str, Any]:
        """Get DLQ statistics."""
        entries = await self.list_entries(limit=10000)
        status_counts: dict[str, int] = {}
        for entry in entries:
            s = entry.get("status", "unknown")
            status_counts[s] = status_counts.get(s, 0) + 1

        return {
            "namespace": self._namespace,
            "total_entries": len(entries),
            "status_counts": status_counts,
        }
