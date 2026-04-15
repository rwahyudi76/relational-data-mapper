"""Transfer statistics service — aggregated data movement metrics.

Tracks total rows transferred this month by source, target, and user.
Provides summary endpoints for billing and reporting dashboards.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import Float, Integer, String, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.job import Job, JobStatus

logger = structlog.get_logger(__name__)


async def get_transfer_summary(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> dict[str, Any]:
    """Aggregated transfer stats for the given period (default: current month)."""
    now = datetime.now(timezone.utc)
    if not from_date:
        from_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if not to_date:
        to_date = now

    query = select(
        func.count(Job.id).label("total_jobs"),
        func.sum(Job.processed_rows).label("total_rows_processed"),
        func.sum(Job.failed_rows).label("total_rows_failed"),
        func.sum(Job.skipped_rows).label("total_rows_skipped"),
        func.avg(Job.processed_rows).label("avg_rows_per_job"),
    ).where(
        Job.created_at.between(from_date, to_date),
        Job.status.in_([JobStatus.COMPLETED, JobStatus.FAILED]),
    )

    result = (await session.execute(query)).one()

    return {
        "period": {
            "from": from_date.isoformat(),
            "to": to_date.isoformat(),
        },
        "total_jobs": result.total_jobs or 0,
        "total_rows_processed": result.total_rows_processed or 0,
        "total_rows_failed": result.total_rows_failed or 0,
        "total_rows_skipped": result.total_rows_skipped or 0,
        "avg_rows_per_job": round(result.avg_rows_per_job or 0, 2),
    }


async def get_stats_by_user(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Transfer stats grouped by user (initiated_by)."""
    now = datetime.now(timezone.utc)
    if not from_date:
        from_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if not to_date:
        to_date = now

    query = (
        select(
            Job.initiated_by,
            func.count(Job.id).label("job_count"),
            func.sum(Job.processed_rows).label("rows_processed"),
            func.sum(Job.failed_rows).label("rows_failed"),
        )
        .where(
            Job.created_at.between(from_date, to_date),
            Job.status.in_([JobStatus.COMPLETED, JobStatus.FAILED]),
        )
        .group_by(Job.initiated_by)
        .order_by(func.sum(Job.processed_rows).desc())
        .limit(limit)
    )

    result = await session.execute(query)
    return [
        {
            "user_id": str(row.initiated_by),
            "job_count": row.job_count,
            "rows_processed": row.rows_processed or 0,
            "rows_failed": row.rows_failed or 0,
        }
        for row in result.all()
    ]


async def get_stats_by_project(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Transfer stats grouped by project."""
    now = datetime.now(timezone.utc)
    if not from_date:
        from_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if not to_date:
        to_date = now

    query = (
        select(
            Job.project_id,
            func.count(Job.id).label("job_count"),
            func.sum(Job.processed_rows).label("rows_processed"),
            func.sum(Job.failed_rows).label("rows_failed"),
        )
        .where(
            Job.created_at.between(from_date, to_date),
            Job.status.in_([JobStatus.COMPLETED, JobStatus.FAILED]),
        )
        .group_by(Job.project_id)
        .order_by(func.sum(Job.processed_rows).desc())
        .limit(limit)
    )

    result = await session.execute(query)
    return [
        {
            "project_id": str(row.project_id),
            "job_count": row.job_count,
            "rows_processed": row.rows_processed or 0,
            "rows_failed": row.rows_failed or 0,
        }
        for row in result.all()
    ]


async def get_daily_trend(
    session: AsyncSession,
    *,
    days: int = 30,
) -> list[dict[str, Any]]:
    """Daily row counts for the last N days."""
    from_date = datetime.now(timezone.utc) - timedelta(days=days)
    bucket = func.date_trunc("day", Job.created_at).label("day")

    query = (
        select(
            bucket,
            func.count(Job.id).label("jobs"),
            func.sum(Job.processed_rows).label("rows"),
        )
        .where(Job.created_at >= from_date)
        .group_by(bucket)
        .order_by(bucket)
    )

    result = await session.execute(query)
    return [
        {
            "date": row.day.isoformat() if row.day else None,
            "jobs": row.jobs,
            "rows": row.rows or 0,
        }
        for row in result.all()
    ]
