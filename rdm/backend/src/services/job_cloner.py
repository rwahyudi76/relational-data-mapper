"""Job Cloner — clone job configurations to create new jobs.

Provides:
    - Clone a job config to create a new job
    - Re-run with updated source data or config overrides
    - Preserves mapping, project, and config from the original

Usage:
    cloner = JobCloner(session)
    new_job = await cloner.clone(original_job_id, initiated_by, overrides={...})
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select

from src.errors.base import NotFoundError
from src.models.job import Job, JobStatus, JobType

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


class JobCloner:
    """Clone job configurations to create new execution jobs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def clone(
        self,
        source_job_id: uuid.UUID,
        initiated_by: uuid.UUID,
        *,
        config_overrides: dict[str, Any] | None = None,
        new_job_type: JobType | None = None,
    ) -> Job:
        """Clone a job configuration into a new job.

        Args:
            source_job_id: ID of the job to clone.
            initiated_by: User ID who initiated the clone.
            config_overrides: Optional dict to override config values.
            new_job_type: Optional new job type (defaults to original).

        Returns:
            The newly created Job record (status=PENDING).
        """
        # Load original job
        result = await self._session.execute(
            select(Job).where(Job.id == source_job_id)
        )
        original = result.scalar_one_or_none()

        if not original:
            raise NotFoundError(
                f"Job {source_job_id} not found",
                code="RDM-4002",
            )

        # Merge configs
        merged_config = {**(original.config or {})}
        if config_overrides:
            merged_config.update(config_overrides)

        # Track lineage
        merged_config["cloned_from_job_id"] = str(source_job_id)

        # Remove stale keys
        merged_config.pop("source_data", None)  # Force re-read from source DB
        merged_config.pop("retry_of_job_id", None)

        new_job = Job(
            project_id=original.project_id,
            mapping_id=original.mapping_id,
            initiated_by=initiated_by,
            job_type=new_job_type or original.job_type,
            status=JobStatus.PENDING,
            config=merged_config,
        )
        self._session.add(new_job)
        await self._session.flush()

        logger.info(
            "job_cloned",
            source_job_id=str(source_job_id),
            new_job_id=str(new_job.id),
            initiated_by=str(initiated_by),
        )
        return new_job

    async def clone_and_run(
        self,
        source_job_id: uuid.UUID,
        initiated_by: uuid.UUID,
        *,
        config_overrides: dict[str, Any] | None = None,
    ) -> tuple[Job, str]:
        """Clone a job and immediately enqueue it for execution.

        Returns:
            Tuple of (new_job, celery_task_id).
        """
        new_job = await self.clone(
            source_job_id,
            initiated_by,
            config_overrides=config_overrides,
        )

        from src.tasks.etl_task import run_etl_job

        task = run_etl_job.delay(str(new_job.id), config_overrides)
        new_job.celery_task_id = task.id
        new_job.status = JobStatus.QUEUED
        await self._session.flush()

        logger.info(
            "cloned_job_enqueued",
            job_id=str(new_job.id),
            celery_task_id=task.id,
        )
        return new_job, task.id

    async def get_clone_history(
        self, job_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        """Get the clone lineage for a job.

        Follows the cloned_from_job_id chain backwards.
        """
        history: list[dict[str, Any]] = []
        current_id = job_id
        seen: set[str] = set()

        while current_id and str(current_id) not in seen:
            seen.add(str(current_id))
            result = await self._session.execute(
                select(Job).where(Job.id == current_id)
            )
            job = result.scalar_one_or_none()
            if not job:
                break

            history.append({
                "job_id": str(job.id),
                "status": job.status.value,
                "job_type": job.job_type.value,
                "total_rows": job.total_rows,
                "processed_rows": job.processed_rows,
                "failed_rows": job.failed_rows,
                "created_at": job.created_at.isoformat() if job.created_at else None,
            })

            # Follow lineage
            config = job.config or {}
            parent_id = config.get("cloned_from_job_id")
            if parent_id:
                try:
                    current_id = uuid.UUID(parent_id)
                except ValueError:
                    break
            else:
                break

        return list(reversed(history))
