"""Checkpoint & Resume — save and restore execution progress.

Provides:
    - Save progress every N batches (configurable, default 10)
    - On failure/restart: resume from last checkpoint
    - Checkpoint storage in Redis with job_id key and 24h TTL
    - Atomic checkpoint writes

Usage:
    cp = CheckpointManager(job_id)
    await cp.save(batch_idx=50, processed_rows=25000, state={...})
    checkpoint = await cp.load()
    if checkpoint:
        resume_from = checkpoint["batch_idx"]
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog

from src.cache.redis import get_redis

if TYPE_CHECKING:
    import uuid

logger = structlog.get_logger(__name__)

# Redis key prefix and TTL
CHECKPOINT_PREFIX = "rdm:checkpoint"
CHECKPOINT_TTL = 86400  # 24 hours


class CheckpointManager:
    """Manages execution checkpoints in Redis for crash recovery."""

    def __init__(
        self,
        job_id: uuid.UUID | str,
        *,
        interval: int = 10,
    ) -> None:
        """Initialize checkpoint manager.

        Args:
            job_id: The job UUID to checkpoint.
            interval: Save checkpoint every N batches.
        """
        self._job_id = str(job_id)
        self._interval = max(1, interval)
        self._key = f"{CHECKPOINT_PREFIX}:{self._job_id}"
        self._batch_counter = 0

    @property
    def interval(self) -> int:
        return self._interval

    def should_checkpoint(self, batch_idx: int) -> bool:
        """Check if a checkpoint should be saved at this batch index."""
        return (batch_idx + 1) % self._interval == 0

    async def save(
        self,
        batch_idx: int,
        processed_rows: int,
        *,
        failed_rows: int = 0,
        state: dict[str, Any] | None = None,
    ) -> None:
        """Save a checkpoint to Redis.

        Args:
            batch_idx: The index of the last completed batch.
            processed_rows: Total rows processed so far.
            failed_rows: Total rows failed so far.
            state: Optional extra state to persist (e.g., FK cache).
        """
        checkpoint = {
            "job_id": self._job_id,
            "batch_idx": batch_idx,
            "processed_rows": processed_rows,
            "failed_rows": failed_rows,
            "state": state or {},
            "saved_at": datetime.now(UTC).isoformat(),
            "version": 1,
        }

        try:
            redis = await get_redis()
            await redis.set(
                self._key,
                json.dumps(checkpoint, default=str),
                ex=CHECKPOINT_TTL,
            )
            logger.debug(
                "checkpoint_saved",
                job_id=self._job_id,
                batch_idx=batch_idx,
                processed_rows=processed_rows,
            )
        except Exception as exc:
            logger.warning(
                "checkpoint_save_failed",
                job_id=self._job_id,
                error=str(exc),
            )

    async def load(self) -> dict[str, Any] | None:
        """Load the last checkpoint from Redis.

        Returns:
            Checkpoint dict or None if no checkpoint exists.
        """
        try:
            redis = await get_redis()
            data = await redis.get(self._key)
            if data is None:
                return None

            checkpoint = json.loads(data)
            logger.info(
                "checkpoint_loaded",
                job_id=self._job_id,
                batch_idx=checkpoint.get("batch_idx"),
                processed_rows=checkpoint.get("processed_rows"),
            )
            return checkpoint
        except Exception as exc:
            logger.warning(
                "checkpoint_load_failed",
                job_id=self._job_id,
                error=str(exc),
            )
            return None

    async def clear(self) -> None:
        """Clear the checkpoint for this job."""
        try:
            redis = await get_redis()
            await redis.delete(self._key)
            logger.debug("checkpoint_cleared", job_id=self._job_id)
        except Exception as exc:
            logger.warning(
                "checkpoint_clear_failed",
                job_id=self._job_id,
                error=str(exc),
            )

    async def exists(self) -> bool:
        """Check if a checkpoint exists for this job."""
        try:
            redis = await get_redis()
            return bool(await redis.exists(self._key))
        except Exception:
            return False

    async def get_resume_point(self) -> tuple[int, int] | None:
        """Get the resume point as (batch_idx, processed_rows).

        Returns:
            Tuple of (batch_idx, processed_rows) or None.
        """
        checkpoint = await self.load()
        if checkpoint is None:
            return None
        return (checkpoint["batch_idx"], checkpoint["processed_rows"])


# ── Convenience Functions ────────────────────────────────────────────────


async def save_checkpoint(
    job_id: str | uuid.UUID,
    batch_idx: int,
    processed_rows: int,
    **kwargs: Any,
) -> None:
    """Quick save a checkpoint without instantiating CheckpointManager."""
    mgr = CheckpointManager(job_id)
    await mgr.save(batch_idx, processed_rows, **kwargs)


async def load_checkpoint(job_id: str | uuid.UUID) -> dict[str, Any] | None:
    """Quick load a checkpoint."""
    mgr = CheckpointManager(job_id)
    return await mgr.load()


async def clear_checkpoint(job_id: str | uuid.UUID) -> None:
    """Quick clear a checkpoint."""
    mgr = CheckpointManager(job_id)
    await mgr.clear()
