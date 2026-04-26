"""Job execution routes.

Endpoints:
    POST   /api/v1/jobs              — start a new ETL job
    GET    /api/v1/jobs              — list jobs (paginated)
    GET    /api/v1/jobs/{id}         — job detail + progress
    POST   /api/v1/jobs/{id}/cancel  — cancel a running job
    POST   /api/v1/jobs/{id}/pause   — pause a running job
    POST   /api/v1/jobs/{id}/resume  — resume a paused job
    GET    /api/v1/jobs/{id}/errors  — paginated error list
    POST   /api/v1/jobs/{id}/retry-failed — retry failed rows
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Query
from fastapi.responses import ORJSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from src.db.session import get_session
from src.errors.base import JobNotFoundError, ValidationError
from src.models.job import Job, JobError, JobStatus, JobType
from src.utils.pagination import OffsetParams, paginate_offset

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/jobs", tags=["jobs"])


# ── Request / Response Schemas ───────────────────────────────────────────


class CreateJobRequest(BaseModel):
    project_id: uuid.UUID
    mapping_id: uuid.UUID
    job_type: str = Field(default="full_migration")
    config: dict[str, Any] | None = Field(default=None)
    initiated_by: uuid.UUID

    class Config:
        json_schema_extra = {
            "example": {
                "project_id": "550e8400-e29b-41d4-a716-446655440000",
                "mapping_id": "550e8400-e29b-41d4-a716-446655440001",
                "job_type": "full_migration",
                "config": {"batch_size": 500, "stop_on_first_error": False},
                "initiated_by": "550e8400-e29b-41d4-a716-446655440002",
            }
        }


class JobResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    mapping_id: uuid.UUID | None
    job_type: str
    status: str
    total_rows: int
    processed_rows: int
    failed_rows: int
    skipped_rows: int
    progress_percent: float
    celery_task_id: str | None
    config: dict[str, Any] | None
    result_summary: dict[str, Any] | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class JobErrorResponse(BaseModel):
    id: uuid.UUID
    row_number: int | None
    severity: str
    error_code: str
    error_message: str
    column_name: str | None
    source_value: str | None
    created_at: datetime

    class Config:
        from_attributes = True


# ── Helpers ──────────────────────────────────────────────────────────────


def _job_to_response(job: Job) -> dict[str, Any]:
    """Convert a Job ORM instance to a response dict."""
    return {
        "id": job.id,
        "project_id": job.project_id,
        "mapping_id": job.mapping_id,
        "job_type": job.job_type.value,
        "status": job.status.value,
        "total_rows": job.total_rows,
        "processed_rows": job.processed_rows,
        "failed_rows": job.failed_rows,
        "skipped_rows": job.skipped_rows,
        "progress_percent": job.progress_percent,
        "celery_task_id": job.celery_task_id,
        "config": job.config,
        "result_summary": job.result_summary,
        "error_message": job.error_message,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


async def _get_job_or_404(session: AsyncSession, job_id: uuid.UUID) -> Job:
    """Fetch a job by ID or raise 404."""
    result = await session.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise JobNotFoundError(
            f"Job {job_id} not found",
            code="RDM-4002",
        )
    return job


# ── Routes ───────────────────────────────────────────────────────────────


@router.post("", response_class=ORJSONResponse, status_code=201)
async def create_job(
    body: CreateJobRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Start a new ETL job execution.

    Creates a Job record, enqueues the Celery task, and returns immediately.
    Monitor progress via GET /jobs/{id} or WebSocket channel job:{id}.
    """
    # Validate job type
    try:
        job_type = JobType(body.job_type)
    except ValueError as err:
        raise ValidationError(
            f"Invalid job_type: {body.job_type}. "
            f"Must be one of: {[t.value for t in JobType]}",
            code="RDM-4010",
        ) from err

    # Create job record
    job = Job(
        project_id=body.project_id,
        mapping_id=body.mapping_id,
        initiated_by=body.initiated_by,
        job_type=job_type,
        status=JobStatus.PENDING,
        config=body.config,
    )
    session.add(job)
    await session.flush()

    # Enqueue Celery task
    from src.tasks.etl_task import run_etl_job

    task = run_etl_job.delay(str(job.id), body.config)
    job.celery_task_id = task.id
    job.status = JobStatus.QUEUED
    await session.flush()

    logger.info(
        "job_created",
        job_id=str(job.id),
        job_type=job_type.value,
        celery_task_id=task.id,
    )

    return {"job": _job_to_response(job), "celery_task_id": task.id}


@router.get("", response_class=ORJSONResponse)
async def list_jobs(
    project_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """List jobs with optional filters and pagination."""
    query = select(Job).order_by(Job.created_at.desc())

    if project_id:
        query = query.where(Job.project_id == project_id)
    if status:
        try:
            job_status = JobStatus(status)
            query = query.where(Job.status == job_status)
        except ValueError as err:
            raise ValidationError(
                f"Invalid status filter: {status}",
                code="RDM-4011",
            ) from err

    params = OffsetParams(page=page, page_size=page_size)
    page_result = await paginate_offset(session, query, params)

    return {
        "items": [_job_to_response(j) for j in page_result.items],
        "total": page_result.total,
        "page": page_result.page,
        "page_size": page_result.page_size,
        "total_pages": page_result.total_pages,
        "has_next": page_result.has_next,
        "has_prev": page_result.has_prev,
    }


@router.get("/{job_id}", response_class=ORJSONResponse)
async def get_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get job detail including progress information."""
    job = await _get_job_or_404(session, job_id)

    response = _job_to_response(job)

    # Add error count
    error_count_result = await session.execute(
        select(func.count()).select_from(JobError).where(JobError.job_id == job_id)
    )
    response["error_count"] = error_count_result.scalar() or 0

    return {"job": response}


@router.post("/{job_id}/cancel", response_class=ORJSONResponse)
async def cancel_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Cancel a running or queued job."""
    job = await _get_job_or_404(session, job_id)

    if job.status not in (JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.PAUSED):
        raise ValidationError(
            f"Cannot cancel job in {job.status.value} state",
            code="RDM-4012",
        )

    # Send cancel signal via Redis
    from src.tasks.etl_task import send_cancel_signal
    await send_cancel_signal(str(job_id))

    # Also revoke Celery task if queued
    if job.celery_task_id:
        from src.tasks.celery_app import celery_app
        celery_app.control.revoke(job.celery_task_id, terminate=True)

    job.status = JobStatus.CANCELLED
    job.completed_at = datetime.now(UTC)
    await session.flush()

    logger.info("job_cancelled", job_id=str(job_id))
    return {"job": _job_to_response(job), "message": "Job cancellation requested"}


@router.post("/{job_id}/pause", response_class=ORJSONResponse)
async def pause_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Pause a running job."""
    job = await _get_job_or_404(session, job_id)

    if job.status != JobStatus.RUNNING:
        raise ValidationError(
            f"Cannot pause job in {job.status.value} state. Must be RUNNING.",
            code="RDM-4013",
        )

    from src.tasks.etl_task import send_pause_signal
    await send_pause_signal(str(job_id))

    job.status = JobStatus.PAUSED
    await session.flush()

    logger.info("job_paused", job_id=str(job_id))
    return {"job": _job_to_response(job), "message": "Job paused"}


@router.post("/{job_id}/resume", response_class=ORJSONResponse)
async def resume_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Resume a paused job."""
    job = await _get_job_or_404(session, job_id)

    if job.status != JobStatus.PAUSED:
        raise ValidationError(
            f"Cannot resume job in {job.status.value} state. Must be PAUSED.",
            code="RDM-4014",
        )

    from src.tasks.etl_task import clear_pause_signal
    await clear_pause_signal(str(job_id))

    job.status = JobStatus.RUNNING
    await session.flush()

    logger.info("job_resumed", job_id=str(job_id))
    return {"job": _job_to_response(job), "message": "Job resumed"}


@router.get("/{job_id}/errors", response_class=ORJSONResponse)
async def list_job_errors(
    job_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    error_code: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """List errors for a specific job with pagination."""
    # Verify job exists
    await _get_job_or_404(session, job_id)

    query = (
        select(JobError)
        .where(JobError.job_id == job_id)
        .order_by(JobError.row_number.asc())
    )

    if error_code:
        query = query.where(JobError.error_code == error_code)

    params = OffsetParams(page=page, page_size=page_size)
    page_result = await paginate_offset(session, query, params)

    return {
        "items": [
            {
                "id": e.id,
                "row_number": e.row_number,
                "severity": e.severity.value,
                "error_code": e.error_code,
                "error_message": e.error_message,
                "column_name": e.column_name,
                "source_value": e.source_value,
                "context": e.context,
                "created_at": e.created_at,
            }
            for e in page_result.items
        ],
        "total": page_result.total,
        "page": page_result.page,
        "page_size": page_result.page_size,
        "total_pages": page_result.total_pages,
        "has_next": page_result.has_next,
    }


@router.post("/{job_id}/retry-failed", response_class=ORJSONResponse, status_code=201)
async def retry_failed_rows(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Retry all failed rows from a completed/failed job.

    Creates a new job with only the failed rows as source data.
    """
    original_job = await _get_job_or_404(session, job_id)

    if original_job.status not in (JobStatus.COMPLETED, JobStatus.FAILED):
        raise ValidationError(
            "Can only retry failed rows from COMPLETED or FAILED jobs",
            code="RDM-4015",
        )

    # Collect failed row data from errors
    error_result = await session.execute(
        select(JobError)
        .where(JobError.job_id == job_id, JobError.context.isnot(None))
    )
    errors = list(error_result.scalars().all())

    if not errors:
        return {"message": "No failed rows with source data to retry", "new_job_id": None}

    # Extract source data from error contexts
    failed_source_data = [e.context for e in errors if e.context]

    # Create new retry job
    retry_config = {
        **(original_job.config or {}),
        "source_data": failed_source_data,
        "retry_of_job_id": str(job_id),
    }

    new_job = Job(
        project_id=original_job.project_id,
        mapping_id=original_job.mapping_id,
        initiated_by=original_job.initiated_by,
        job_type=original_job.job_type,
        status=JobStatus.PENDING,
        config=retry_config,
    )
    session.add(new_job)
    await session.flush()

    # Enqueue
    from src.tasks.etl_task import run_etl_job
    task = run_etl_job.delay(str(new_job.id))
    new_job.celery_task_id = task.id
    new_job.status = JobStatus.QUEUED
    await session.flush()

    logger.info(
        "retry_job_created",
        original_job_id=str(job_id),
        new_job_id=str(new_job.id),
        failed_rows=len(failed_source_data),
    )

    return {
        "message": f"Retry job created with {len(failed_source_data)} failed rows",
        "new_job": _job_to_response(new_job),
    }
