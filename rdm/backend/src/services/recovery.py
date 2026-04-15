"""Self-healing service — auto-recover from common failure modes.

Capabilities:
    - Auto-restart unhealthy workers
    - Recover stuck jobs (running but no heartbeat)
    - Clear stale locks
    - Reset dead-letter queue items
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import DateTime, String, Text, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from src.cache.redis import get_redis
from src.db.base import Base, UUIDMixin, TimestampMixin
from src.models.job import Job, JobStatus

logger = structlog.get_logger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────

STUCK_JOB_TIMEOUT_MINUTES = 30
STALE_LOCK_TIMEOUT_MINUTES = 15
MAX_AUTO_RETRIES = 3


# ── Recovery event model ────────────────────────────────────────────────────


class RecoveryEvent(UUIDMixin, TimestampMixin, Base):
    """Record of an automatic recovery action."""

    __tablename__ = "recovery_events"

    recovery_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_id: Mapped[str] = mapped_column(String(255), nullable=False)
    action_taken: Mapped[str] = mapped_column(String(255), nullable=False)
    success: Mapped[bool] = mapped_column(nullable=False, default=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return f"<RecoveryEvent {self.recovery_type} {self.target_type}/{self.target_id}>"


# ── Stuck job recovery ──────────────────────────────────────────────────────


async def recover_stuck_jobs(
    session: AsyncSession,
    *,
    timeout_minutes: int = STUCK_JOB_TIMEOUT_MINUTES,
) -> list[dict[str, Any]]:
    """Find and recover jobs stuck in RUNNING state with no progress.

    A job is considered stuck if:
    - Status is RUNNING
    - updated_at is older than timeout_minutes
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=timeout_minutes)

    query = select(Job).where(
        Job.status == JobStatus.RUNNING,
        Job.updated_at < cutoff,
    )
    result = await session.execute(query)
    stuck_jobs = result.scalars().all()

    recovered = []
    for job in stuck_jobs:
        try:
            # Mark as failed with recovery note
            job.status = JobStatus.FAILED
            job.error_message = (
                f"Auto-recovered: job stuck for >{timeout_minutes} minutes. "
                f"Last update: {job.updated_at.isoformat() if job.updated_at else 'unknown'}"
            )
            job.completed_at = datetime.now(timezone.utc)

            # Record recovery event
            event = RecoveryEvent(
                recovery_type="stuck_job",
                target_type="job",
                target_id=str(job.id),
                action_taken="marked_failed",
                success=True,
                details={
                    "timeout_minutes": timeout_minutes,
                    "last_updated": job.updated_at.isoformat() if job.updated_at else None,
                    "processed_rows": job.processed_rows,
                    "total_rows": job.total_rows,
                },
            )
            session.add(event)

            recovered.append({
                "job_id": str(job.id),
                "project_id": str(job.project_id),
                "progress": f"{job.processed_rows}/{job.total_rows}",
                "stuck_since": job.updated_at.isoformat() if job.updated_at else None,
            })

            logger.warning(
                "stuck_job_recovered",
                job_id=str(job.id),
                processed=job.processed_rows,
                total=job.total_rows,
            )
        except Exception as exc:
            logger.error("stuck_job_recovery_failed", job_id=str(job.id), error=str(exc))

    if recovered:
        await session.flush()

    return recovered


# ── Stale lock cleanup ──────────────────────────────────────────────────────


async def clear_stale_locks(
    *,
    timeout_minutes: int = STALE_LOCK_TIMEOUT_MINUTES,
    lock_prefix: str = "rdm:lock:",
) -> list[dict[str, Any]]:
    """Clear Redis locks that have exceeded their expected TTL.

    Scans for locks with the given prefix and removes those
    that appear stale (no TTL or TTL exceeds expectations).
    """
    redis = get_redis()
    if not redis:
        logger.warning("stale_lock_cleanup_skipped", reason="Redis unavailable")
        return []

    cleared: list[dict[str, Any]] = []

    try:
        cursor = "0"
        while cursor:
            cursor, keys = await redis.scan(
                cursor=cursor,  # type: ignore
                match=f"{lock_prefix}*",
                count=100,
            )
            for key in keys:
                key_str = key.decode() if isinstance(key, bytes) else key
                ttl = await redis.ttl(key_str)

                # Lock with no TTL or excessive TTL is stale
                if ttl == -1 or ttl > timeout_minutes * 60:
                    await redis.delete(key_str)
                    cleared.append({
                        "key": key_str,
                        "ttl_seconds": ttl,
                        "action": "deleted",
                    })
                    logger.info("stale_lock_cleared", key=key_str, ttl=ttl)

            if cursor == 0 or cursor == b"0":
                break

    except Exception as exc:
        logger.error("stale_lock_cleanup_failed", error=str(exc))

    return cleared


# ── Worker health check ─────────────────────────────────────────────────────


async def check_worker_health() -> dict[str, Any]:
    """Check Celery worker health and restart unhealthy ones."""
    result: dict[str, Any] = {"workers": [], "actions": []}

    try:
        from src.tasks.celery_app import celery_app

        inspector = celery_app.control.inspect(timeout=3.0)
        ping_result = inspector.ping() or {}
        stats = inspector.stats() or {}

        for worker_name in stats:
            is_responsive = worker_name in ping_result
            worker_info = {
                "name": worker_name,
                "responsive": is_responsive,
                "uptime": stats[worker_name].get("clock", "unknown"),
                "pool": stats[worker_name].get("pool", {}).get("implementation", "unknown"),
            }
            result["workers"].append(worker_info)

            if not is_responsive:
                # Attempt to restart via pool_restart
                try:
                    celery_app.control.pool_restart(
                        destination=[worker_name],
                        reload=True,
                    )
                    result["actions"].append({
                        "worker": worker_name,
                        "action": "pool_restart",
                        "success": True,
                    })
                    logger.warning("worker_restarted", worker=worker_name)
                except Exception as exc:
                    result["actions"].append({
                        "worker": worker_name,
                        "action": "pool_restart",
                        "success": False,
                        "error": str(exc),
                    })

    except Exception as exc:
        logger.error("worker_health_check_failed", error=str(exc))
        result["error"] = str(exc)

    return result


# ── Queued job cleanup ──────────────────────────────────────────────────────


async def recover_orphaned_queued_jobs(
    session: AsyncSession,
    *,
    timeout_minutes: int = 60,
) -> list[dict[str, Any]]:
    """Recover jobs stuck in QUEUED state (Celery never picked them up)."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=timeout_minutes)

    query = select(Job).where(
        Job.status == JobStatus.QUEUED,
        Job.updated_at < cutoff,
    )
    result = await session.execute(query)
    orphaned = result.scalars().all()

    recovered = []
    for job in orphaned:
        job.status = JobStatus.PENDING
        job.error_message = f"Auto-recovered: re-queued after {timeout_minutes}min in QUEUED state."

        event = RecoveryEvent(
            recovery_type="orphaned_queued",
            target_type="job",
            target_id=str(job.id),
            action_taken="reset_to_pending",
            success=True,
            details={"timeout_minutes": timeout_minutes},
        )
        session.add(event)

        recovered.append({"job_id": str(job.id), "action": "reset_to_pending"})
        logger.warning("orphaned_job_recovered", job_id=str(job.id))

    if recovered:
        await session.flush()

    return recovered


# ── Full recovery sweep ─────────────────────────────────────────────────────


async def run_recovery_sweep(session: AsyncSession) -> dict[str, Any]:
    """Execute all recovery actions in a single sweep."""
    results: dict[str, Any] = {}

    results["stuck_jobs"] = await recover_stuck_jobs(session)
    results["stale_locks"] = await clear_stale_locks()
    results["worker_health"] = await check_worker_health()
    results["orphaned_queued"] = await recover_orphaned_queued_jobs(session)

    total_actions = sum(len(v) if isinstance(v, list) else 0 for v in results.values())
    results["total_recovery_actions"] = total_actions

    logger.info("recovery_sweep_complete", total_actions=total_actions)
    return results
