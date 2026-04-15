"""Error Tracker — row-level error storage, querying, and CSV export.

Provides:
    - Row-level error storage: row_num, error_type, message, raw_data
    - Error types: VALIDATION, TRANSFORMATION, FK_NOT_FOUND, DUPLICATE, DB_ERROR
    - Paginated error queries with filtering
    - Export errors as CSV for download

Usage:
    tracker = ErrorTracker(session, job_id)
    await tracker.add_error(row_num=42, error_type="VALIDATION", message="...")
    csv_bytes = await tracker.export_csv()
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.job import JobError, JobErrorSeverity

logger = structlog.get_logger(__name__)


class ErrorType(str, Enum):
    VALIDATION = "VALIDATION"
    TRANSFORMATION = "TRANSFORMATION"
    FK_NOT_FOUND = "FK_NOT_FOUND"
    DUPLICATE = "DUPLICATE"
    DB_ERROR = "DB_ERROR"


class ErrorTracker:
    """Manages row-level error tracking for a job execution."""

    def __init__(self, session: AsyncSession, job_id: uuid.UUID) -> None:
        self._session = session
        self._job_id = job_id
        self._buffer: list[JobError] = []
        self._buffer_limit = 100  # Flush every 100 errors

    async def add_error(
        self,
        row_num: int,
        error_type: str | ErrorType,
        message: str,
        *,
        column_name: str | None = None,
        source_value: str | None = None,
        raw_data: dict[str, Any] | None = None,
        severity: JobErrorSeverity = JobErrorSeverity.ERROR,
    ) -> None:
        """Add a single row-level error.

        Buffers errors and flushes in batches for performance.
        """
        if isinstance(error_type, ErrorType):
            error_code = error_type.value
        else:
            error_code = error_type

        error = JobError(
            job_id=self._job_id,
            row_number=row_num,
            severity=severity,
            error_code=error_code,
            error_message=message[:2000],
            column_name=column_name,
            source_value=str(source_value)[:500] if source_value else None,
            context=raw_data,
        )
        self._buffer.append(error)

        if len(self._buffer) >= self._buffer_limit:
            await self.flush()

    async def add_errors_bulk(
        self, errors: list[dict[str, Any]]
    ) -> None:
        """Add multiple errors at once.

        Each dict must have: row_num, error_type, message.
        Optional: column_name, source_value, raw_data.
        """
        for e in errors:
            await self.add_error(
                row_num=e["row_num"],
                error_type=e["error_type"],
                message=e["message"],
                column_name=e.get("column_name"),
                source_value=e.get("source_value"),
                raw_data=e.get("raw_data"),
            )

    async def flush(self) -> int:
        """Flush buffered errors to the database. Returns count flushed."""
        if not self._buffer:
            return 0

        count = len(self._buffer)
        self._session.add_all(self._buffer)
        await self._session.flush()
        self._buffer.clear()

        logger.debug(
            "errors_flushed",
            job_id=str(self._job_id),
            count=count,
        )
        return count

    async def get_error_count(self) -> int:
        """Get total error count for the job."""
        result = await self._session.execute(
            select(func.count())
            .select_from(JobError)
            .where(JobError.job_id == self._job_id)
        )
        return result.scalar() or 0

    async def get_error_counts_by_type(self) -> dict[str, int]:
        """Get error counts grouped by error_code."""
        result = await self._session.execute(
            select(JobError.error_code, func.count())
            .where(JobError.job_id == self._job_id)
            .group_by(JobError.error_code)
        )
        return {row[0]: row[1] for row in result.all()}

    async def get_errors(
        self,
        *,
        error_type: str | None = None,
        severity: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[JobError]:
        """Fetch errors with optional filtering."""
        query = (
            select(JobError)
            .where(JobError.job_id == self._job_id)
            .order_by(JobError.row_number.asc())
        )

        if error_type:
            query = query.where(JobError.error_code == error_type)
        if severity:
            try:
                sev = JobErrorSeverity(severity)
                query = query.where(JobError.severity == sev)
            except ValueError:
                pass

        query = query.offset(offset).limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def export_csv(self) -> bytes:
        """Export all errors for the job as CSV bytes.

        Columns: row_number, error_type, severity, message, column_name,
                 source_value, created_at
        """
        errors = await self._session.execute(
            select(JobError)
            .where(JobError.job_id == self._job_id)
            .order_by(JobError.row_number.asc())
        )
        all_errors = list(errors.scalars().all())

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "row_number",
            "error_type",
            "severity",
            "message",
            "column_name",
            "source_value",
            "created_at",
        ])

        for e in all_errors:
            writer.writerow([
                e.row_number,
                e.error_code,
                e.severity.value,
                e.error_message,
                e.column_name or "",
                e.source_value or "",
                e.created_at.isoformat() if e.created_at else "",
            ])

        csv_bytes = output.getvalue().encode("utf-8")
        output.close()

        logger.info(
            "errors_exported_csv",
            job_id=str(self._job_id),
            error_count=len(all_errors),
            size_bytes=len(csv_bytes),
        )
        return csv_bytes

    async def clear_errors(self) -> int:
        """Delete all errors for the job. Returns count deleted."""
        from sqlalchemy import delete

        result = await self._session.execute(
            delete(JobError).where(JobError.job_id == self._job_id)
        )
        await self._session.flush()
        count = result.rowcount
        logger.info(
            "errors_cleared",
            job_id=str(self._job_id),
            count=count,
        )
        return count
