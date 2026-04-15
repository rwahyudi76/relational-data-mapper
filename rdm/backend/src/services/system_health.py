"""System health dashboard service — real-time infrastructure status.

Reports active jobs, worker status, Redis memory, DB connection pool,
Celery queue depth, and overall system health.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.cache.redis import get_redis
from src.config import get_settings
from src.db.session import async_engine
from src.models.job import Job, JobStatus

logger = structlog.get_logger(__name__)


async def get_system_health(session: AsyncSession) -> dict[str, Any]:
    """Comprehensive system health check — aggregates all subsystem statuses."""
    start = time.perf_counter()
    health: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "healthy",
        "components": {},
    }

    # Database health
    health["components"]["database"] = await _check_database(session)

    # Redis health
    health["components"]["redis"] = await _check_redis()

    # Active jobs
    health["components"]["jobs"] = await _check_jobs(session)

    # Celery workers
    health["components"]["workers"] = await _check_workers()

    # System resources
    health["components"]["system"] = _check_system_resources()

    # Determine overall status
    statuses = [c.get("status") for c in health["components"].values()]
    if any(s == "critical" for s in statuses):
        health["status"] = "critical"
    elif any(s == "degraded" for s in statuses):
        health["status"] = "degraded"

    health["response_time_ms"] = round((time.perf_counter() - start) * 1000, 2)
    return health


async def _check_database(session: AsyncSession) -> dict[str, Any]:
    """Check PostgreSQL health and connection pool stats."""
    try:
        result = await session.execute(text("SELECT 1"))
        result.scalar()

        pool = async_engine.pool
        return {
            "status": "healthy",
            "pool_size": pool.size(),
            "checked_in": pool.checkedin(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
            "pool_max": pool.size() + async_engine.pool._max_overflow,
        }
    except Exception as exc:
        logger.error("db_health_check_failed", error=str(exc))
        return {"status": "critical", "error": str(exc)}


async def _check_redis() -> dict[str, Any]:
    """Check Redis connectivity and memory usage."""
    try:
        redis = get_redis()
        if redis is None:
            return {"status": "degraded", "error": "Redis not initialized"}

        info = await redis.info("memory")
        ping_start = time.perf_counter()
        await redis.ping()
        ping_ms = (time.perf_counter() - ping_start) * 1000

        used_memory = info.get("used_memory", 0)
        max_memory = info.get("maxmemory", 0)
        memory_pct = (used_memory / max_memory * 100) if max_memory > 0 else 0

        status = "healthy"
        if memory_pct > 90:
            status = "critical"
        elif memory_pct > 75:
            status = "degraded"

        return {
            "status": status,
            "ping_ms": round(ping_ms, 2),
            "used_memory_bytes": used_memory,
            "used_memory_human": info.get("used_memory_human", "unknown"),
            "max_memory_bytes": max_memory,
            "memory_usage_percent": round(memory_pct, 2),
            "connected_clients": info.get("connected_clients", 0),
        }
    except Exception as exc:
        logger.error("redis_health_check_failed", error=str(exc))
        return {"status": "critical", "error": str(exc)}


async def _check_jobs(session: AsyncSession) -> dict[str, Any]:
    """Active and recent job statistics."""
    try:
        # Active jobs
        active_q = select(func.count()).where(
            Job.status.in_([JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.PENDING])
        )
        active_count = (await session.execute(active_q)).scalar() or 0

        # Running jobs breakdown
        running_q = (
            select(Job.status, func.count().label("count"))
            .where(Job.status.in_([JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.PENDING]))
            .group_by(Job.status)
        )
        result = await session.execute(running_q)
        breakdown = {row.status.value: row.count for row in result.all()}

        return {
            "status": "healthy" if active_count < 50 else "degraded",
            "active_jobs": active_count,
            "breakdown": breakdown,
        }
    except Exception as exc:
        logger.error("jobs_health_check_failed", error=str(exc))
        return {"status": "degraded", "error": str(exc)}


async def _check_workers() -> dict[str, Any]:
    """Check Celery worker status via broker inspection."""
    try:
        from src.tasks.celery_app import celery_app

        inspector = celery_app.control.inspect(timeout=2.0)
        active = inspector.active() or {}
        stats = inspector.stats() or {}

        worker_count = len(stats)
        active_tasks = sum(len(tasks) for tasks in active.values())

        # Queue depth
        redis = get_redis()
        queue_depth = 0
        if redis:
            for queue_name in ("default", "migration", "validation", "notification"):
                depth = await redis.llen(queue_name) or 0
                queue_depth += depth

        status = "healthy"
        if worker_count == 0:
            status = "critical"
        elif queue_depth > 100:
            status = "degraded"

        return {
            "status": status,
            "worker_count": worker_count,
            "active_tasks": active_tasks,
            "queue_depth": queue_depth,
            "workers": list(stats.keys()),
        }
    except Exception as exc:
        logger.error("worker_health_check_failed", error=str(exc))
        return {"status": "degraded", "error": str(exc), "worker_count": 0}


def _check_system_resources() -> dict[str, Any]:
    """Basic system resource check (CPU, memory via /proc or os)."""
    try:
        import resource

        rusage = resource.getrusage(resource.RUSAGE_SELF)
        return {
            "status": "healthy",
            "pid": os.getpid(),
            "max_rss_mb": round(rusage.ru_maxrss / 1024, 2),  # macOS: bytes, Linux: KB
            "user_time_s": round(rusage.ru_utime, 2),
            "system_time_s": round(rusage.ru_stime, 2),
        }
    except Exception as exc:
        return {"status": "degraded", "error": str(exc)}
