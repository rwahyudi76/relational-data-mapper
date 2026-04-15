"""Error analytics service — aggregate, trend, and surface error patterns.

Provides top-N most common errors, breakdown by type/column/source,
and time-series trend data for monitoring dashboards.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import Float, Integer, String, case, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.job import Job, JobError, JobErrorSeverity, JobStatus

logger = structlog.get_logger(__name__)


async def get_top_errors(
    session: AsyncSession,
    *,
    limit: int = 10,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    project_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Return the top N most common errors grouped by error_code + message."""
    query = (
        select(
            JobError.error_code,
            JobError.error_message,
            JobError.severity,
            func.count().label("occurrence_count"),
            func.count(func.distinct(JobError.job_id)).label("affected_jobs"),
        )
        .group_by(JobError.error_code, JobError.error_message, JobError.severity)
        .order_by(func.count().desc())
        .limit(limit)
    )

    if from_date:
        query = query.where(JobError.created_at >= from_date)
    if to_date:
        query = query.where(JobError.created_at <= to_date)
    if project_id:
        query = query.join(Job, Job.id == JobError.job_id).where(Job.project_id == project_id)

    result = await session.execute(query)
    return [
        {
            "error_code": row.error_code,
            "error_message": row.error_message,
            "severity": row.severity.value if row.severity else None,
            "occurrence_count": row.occurrence_count,
            "affected_jobs": row.affected_jobs,
        }
        for row in result.all()
    ]


async def get_errors_by_column(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Group errors by column name to identify problematic data fields."""
    query = (
        select(
            JobError.column_name,
            JobError.error_code,
            func.count().label("count"),
        )
        .where(JobError.column_name.is_not(None))
        .group_by(JobError.column_name, JobError.error_code)
        .order_by(func.count().desc())
        .limit(limit)
    )

    if from_date:
        query = query.where(JobError.created_at >= from_date)
    if to_date:
        query = query.where(JobError.created_at <= to_date)

    result = await session.execute(query)
    return [
        {
            "column_name": row.column_name,
            "error_code": row.error_code,
            "count": row.count,
        }
        for row in result.all()
    ]


async def get_error_trend(
    session: AsyncSession,
    *,
    interval: str = "hour",
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return error count over time, bucketed by hour or day."""
    if not to_date:
        to_date = datetime.now(timezone.utc)
    if not from_date:
        from_date = to_date - timedelta(days=7)

    trunc = "hour" if interval == "hour" else "day"
    bucket = func.date_trunc(trunc, JobError.created_at).label("bucket")

    query = (
        select(bucket, func.count().label("count"))
        .where(JobError.created_at.between(from_date, to_date))
        .group_by(bucket)
        .order_by(bucket)
    )

    result = await session.execute(query)
    return [
        {
            "timestamp": row.bucket.isoformat() if row.bucket else None,
            "count": row.count,
        }
        for row in result.all()
    ]


async def get_error_rate(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> dict[str, Any]:
    """Calculate overall error rate: failed_rows / total_rows."""
    query = select(
        func.sum(Job.processed_rows).label("total_processed"),
        func.sum(Job.failed_rows).label("total_failed"),
        func.count(Job.id).label("total_jobs"),
        func.sum(
            case((Job.status == JobStatus.FAILED, 1), else_=0)
        ).label("failed_jobs"),
    )

    if from_date:
        query = query.where(Job.created_at >= from_date)
    if to_date:
        query = query.where(Job.created_at <= to_date)

    result = (await session.execute(query)).one()

    total_processed = result.total_processed or 0
    total_failed = result.total_failed or 0
    error_rate = (total_failed / total_processed * 100) if total_processed > 0 else 0.0

    return {
        "total_processed_rows": total_processed,
        "total_failed_rows": total_failed,
        "row_error_rate_percent": round(error_rate, 4),
        "total_jobs": result.total_jobs or 0,
        "failed_jobs": result.failed_jobs or 0,
        "job_failure_rate_percent": round(
            (result.failed_jobs or 0) / max(result.total_jobs or 1, 1) * 100, 4
        ),
    }


async def get_severity_breakdown(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> dict[str, int]:
    """Count errors by severity level."""
    query = (
        select(
            JobError.severity,
            func.count().label("count"),
        )
        .group_by(JobError.severity)
    )

    if from_date:
        query = query.where(JobError.created_at >= from_date)
    if to_date:
        query = query.where(JobError.created_at <= to_date)

    result = await session.execute(query)
    return {
        row.severity.value if row.severity else "unknown": row.count
        for row in result.all()
    }
