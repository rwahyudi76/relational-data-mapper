"""Celery task wrapping the ETL Execution Engine.

Provides:
    - Async job execution with Celery
    - Job state management: QUEUED, RUNNING, PAUSED, COMPLETED, FAILED, CANCELLED
    - Real-time progress via WebSocket broadcast
    - Cancel / pause support through Redis signalling
    - Automatic retry with backoff on transient failures

Usage:
    from src.tasks.etl_task import run_etl_job
    result = run_etl_job.delay(str(job_id))
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import structlog
from celery import states
from celery.exceptions import SoftTimeLimitExceeded

from src.tasks.base import RDMTask
from src.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

# ── Signal keys in Redis ─────────────────────────────────────────────────

CANCEL_KEY = "rdm:signal:cancel:{job_id}"
PAUSE_KEY = "rdm:signal:pause:{job_id}"


def _run_async(coro: Any) -> Any:
    """Run an async coroutine in a sync Celery worker context."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


async def _execute_job(job_id: str, config_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Async implementation of the ETL job execution."""
    from src.cache.redis import get_redis
    from src.db.session import AsyncSessionFactory
    from src.models.job import Job, JobStatus
    from src.models.mapping import Mapping
    from src.models.transformation import TransformationRule
    from src.services.db_connector import get_connection, get_target_engine
    from src.services.execution_engine import ExecutionConfig, ExecutionEngine

    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    async with AsyncSessionFactory() as session:
        # Load job with relationships
        result = await session.execute(
            select(Job).where(Job.id == uuid.UUID(job_id))
        )
        job = result.scalar_one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")

        if job.status == JobStatus.CANCELLED:
            return {"status": "cancelled", "job_id": job_id}

        # Load mapping
        mapping_result = await session.execute(
            select(Mapping).where(Mapping.id == job.mapping_id)
        )
        mapping = mapping_result.scalar_one_or_none()
        if not mapping:
            job.status = JobStatus.FAILED
            job.error_message = f"Mapping {job.mapping_id} not found"
            await session.commit()
            raise ValueError(job.error_message)

        # Load transformation rules
        rules_result = await session.execute(
            select(TransformationRule)
            .where(TransformationRule.mapping_id == mapping.id)
            .order_by(TransformationRule.order)
        )
        rules = list(rules_result.scalars().all())

        # Load source connection (target connection stored in project config)
        from src.models.connection import Connection, ConnectionRole
        conn_result = await session.execute(
            select(Connection).where(
                Connection.workspace_id == mapping.project_id,
                Connection.role == ConnectionRole.TARGET,
            )
        )
        target_connection = conn_result.scalar_one_or_none()
        if not target_connection:
            job.status = JobStatus.FAILED
            job.error_message = "No target connection found for project"
            await session.commit()
            raise ValueError(job.error_message)

        # Build config
        raw_config = {**(job.config or {}), **(config_overrides or {})}
        exec_config = ExecutionConfig(
            batch_size=raw_config.get("batch_size", 500),
            stop_on_first_error=raw_config.get("stop_on_first_error", False),
            max_errors=raw_config.get("max_errors", 10_000),
            enable_checkpoints=raw_config.get("enable_checkpoints", True),
            checkpoint_interval=raw_config.get("checkpoint_interval", 10),
            dry_run=raw_config.get("dry_run", False),
        )

        # Load source data — from job config or source connection
        source_data: list[dict[str, Any]] = raw_config.get("source_data", [])
        if not source_data:
            # Read from source DB
            source_conn_result = await session.execute(
                select(Connection).where(
                    Connection.workspace_id == mapping.project_id,
                    Connection.role == ConnectionRole.SOURCE,
                )
            )
            source_connection = source_conn_result.scalar_one_or_none()
            if source_connection:
                source_engine = await get_target_engine(source_connection)
                from sqlalchemy import text
                async with source_engine.connect() as conn:
                    rows = await conn.execute(
                        text(f"SELECT * FROM {mapping.source_table}")
                    )
                    columns = list(rows.keys())
                    source_data = [dict(zip(columns, r)) for r in rows.fetchall()]

        # Update job status to QUEUED -> RUNNING
        job.status = JobStatus.QUEUED
        await session.flush()

        # Create and run engine
        engine = ExecutionEngine(
            session=session,
            job=job,
            mapping=mapping,
            source_data=source_data,
            target_connection=target_connection,
            config=exec_config,
            transformation_rules=rules,
        )

        # Monitor cancel/pause signals from Redis
        redis = await get_redis()

        async def _signal_monitor() -> None:
            """Background task to check for cancel/pause signals."""
            while True:
                cancel = await redis.get(CANCEL_KEY.format(job_id=job_id))
                if cancel:
                    engine.cancel()
                    await redis.delete(CANCEL_KEY.format(job_id=job_id))
                    break
                pause = await redis.get(PAUSE_KEY.format(job_id=job_id))
                if pause:
                    engine.pause()
                    await redis.delete(PAUSE_KEY.format(job_id=job_id))
                else:
                    engine.resume()
                await asyncio.sleep(1)

        monitor_task = asyncio.create_task(_signal_monitor())

        try:
            exec_result = await engine.execute()
        finally:
            monitor_task.cancel()
            try:
                await monitor_task
            except asyncio.CancelledError:
                pass

        await session.commit()
        return exec_result.to_dict()


@celery_app.task(
    bind=True,
    base=RDMTask,
    name="src.tasks.etl_task.run_etl_job",
    queue="migration",
    max_retries=2,
    soft_time_limit=3300,
    time_limit=3600,
)
def run_etl_job(
    self: RDMTask,
    job_id: str,
    config_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Celery task that executes an ETL job.

    Args:
        job_id: UUID of the Job record.
        config_overrides: Optional dict to override job.config values.

    Returns:
        ExecutionResult as a dict.
    """
    logger.info("etl_task_starting", job_id=job_id, task_id=self.request.id)

    # Store celery task ID on the job for tracking
    _run_async(_update_celery_task_id(job_id, self.request.id))

    try:
        result = _run_async(_execute_job(job_id, config_overrides))
        logger.info(
            "etl_task_completed",
            job_id=job_id,
            status=result.get("status"),
            processed=result.get("processed_rows"),
        )
        return result

    except SoftTimeLimitExceeded:
        logger.error("etl_task_timeout", job_id=job_id)
        _run_async(_mark_job_failed(job_id, "Task exceeded time limit"))
        raise

    except Exception as exc:
        logger.error(
            "etl_task_error",
            job_id=job_id,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        _run_async(_mark_job_failed(job_id, str(exc)))
        raise


async def _update_celery_task_id(job_id: str, task_id: str) -> None:
    """Store the Celery task ID on the Job record."""
    from src.db.session import AsyncSessionFactory
    from src.models.job import Job
    from sqlalchemy import select

    async with AsyncSessionFactory() as session:
        result = await session.execute(
            select(Job).where(Job.id == uuid.UUID(job_id))
        )
        job = result.scalar_one_or_none()
        if job:
            job.celery_task_id = task_id
            await session.commit()


async def _mark_job_failed(job_id: str, error_msg: str) -> None:
    """Mark a job as failed with an error message."""
    from src.db.session import AsyncSessionFactory
    from src.models.job import Job, JobStatus
    from sqlalchemy import select
    from datetime import datetime, timezone

    async with AsyncSessionFactory() as session:
        result = await session.execute(
            select(Job).where(Job.id == uuid.UUID(job_id))
        )
        job = result.scalar_one_or_none()
        if job:
            job.status = JobStatus.FAILED
            job.error_message = error_msg[:2000]
            job.completed_at = datetime.now(timezone.utc)
            await session.commit()


# ── Cancel / Pause Signal Helpers ────────────────────────────────────────


async def send_cancel_signal(job_id: str) -> None:
    """Set cancel signal in Redis for a running job."""
    from src.cache.redis import get_redis
    redis = await get_redis()
    await redis.set(CANCEL_KEY.format(job_id=job_id), "1", ex=3600)


async def send_pause_signal(job_id: str) -> None:
    """Set pause signal in Redis for a running job."""
    from src.cache.redis import get_redis
    redis = await get_redis()
    await redis.set(PAUSE_KEY.format(job_id=job_id), "1", ex=3600)


async def clear_pause_signal(job_id: str) -> None:
    """Clear pause signal in Redis (resume)."""
    from src.cache.redis import get_redis
    redis = await get_redis()
    await redis.delete(PAUSE_KEY.format(job_id=job_id))
