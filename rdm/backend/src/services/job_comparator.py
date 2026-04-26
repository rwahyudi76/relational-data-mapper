"""Job Comparator — compare results between two job runs.

Provides:
    - Rows added / changed / removed between runs
    - Performance comparison (speed, error rates)
    - Summary diff report

Usage:
    comparator = JobComparator(session, job_a_id, job_b_id)
    diff = await comparator.compare()
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import func, select

from src.models.job import Job, JobError, JobRow

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


@dataclass
class RowDiff:
    """Diff between rows in two job runs."""

    added: int = 0
    removed: int = 0
    changed: int = 0
    unchanged: int = 0


@dataclass
class PerformanceDiff:
    """Performance comparison between two jobs."""

    job_a_elapsed: float = 0.0
    job_b_elapsed: float = 0.0
    job_a_rps: float = 0.0
    job_b_rps: float = 0.0
    speedup_percent: float = 0.0
    job_a_error_rate: float = 0.0
    job_b_error_rate: float = 0.0


@dataclass
class ComparisonResult:
    """Full comparison between two job runs."""

    job_a_id: str
    job_b_id: str
    row_diff: RowDiff = field(default_factory=RowDiff)
    performance: PerformanceDiff = field(default_factory=PerformanceDiff)
    job_a_summary: dict[str, Any] = field(default_factory=dict)
    job_b_summary: dict[str, Any] = field(default_factory=dict)
    error_type_diff: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_a_id": self.job_a_id,
            "job_b_id": self.job_b_id,
            "row_diff": {
                "added": self.row_diff.added,
                "removed": self.row_diff.removed,
                "changed": self.row_diff.changed,
                "unchanged": self.row_diff.unchanged,
            },
            "performance": {
                "job_a_elapsed_sec": round(self.performance.job_a_elapsed, 3),
                "job_b_elapsed_sec": round(self.performance.job_b_elapsed, 3),
                "job_a_rows_per_sec": round(self.performance.job_a_rps, 1),
                "job_b_rows_per_sec": round(self.performance.job_b_rps, 1),
                "speedup_percent": round(self.performance.speedup_percent, 1),
                "job_a_error_rate_percent": round(self.performance.job_a_error_rate, 2),
                "job_b_error_rate_percent": round(self.performance.job_b_error_rate, 2),
            },
            "job_a_summary": self.job_a_summary,
            "job_b_summary": self.job_b_summary,
            "error_type_diff": self.error_type_diff,
        }


class JobComparator:
    """Compare results between two job runs."""

    def __init__(
        self,
        session: AsyncSession,
        job_a_id: uuid.UUID,
        job_b_id: uuid.UUID,
    ) -> None:
        self._session = session
        self._job_a_id = job_a_id
        self._job_b_id = job_b_id

    async def compare(self) -> ComparisonResult:
        """Perform full comparison between two jobs.

        Returns a ComparisonResult with row diffs, performance,
        and error type breakdown.
        """
        job_a = await self._load_job(self._job_a_id)
        job_b = await self._load_job(self._job_b_id)

        if not job_a or not job_b:
            raise ValueError("One or both jobs not found")

        result = ComparisonResult(
            job_a_id=str(self._job_a_id),
            job_b_id=str(self._job_b_id),
        )

        # Job summaries
        result.job_a_summary = self._job_summary(job_a)
        result.job_b_summary = self._job_summary(job_b)

        # Row diff
        result.row_diff = await self._compute_row_diff(job_a, job_b)

        # Performance diff
        result.performance = self._compute_performance(job_a, job_b)

        # Error type comparison
        result.error_type_diff = await self._compare_error_types()

        logger.info(
            "job_comparison_complete",
            job_a=str(self._job_a_id),
            job_b=str(self._job_b_id),
            added=result.row_diff.added,
            removed=result.row_diff.removed,
            changed=result.row_diff.changed,
        )
        return result

    async def _load_job(self, job_id: uuid.UUID) -> Job | None:
        """Load a job by ID."""
        result = await self._session.execute(
            select(Job).where(Job.id == job_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _job_summary(job: Job) -> dict[str, Any]:
        """Extract summary metrics from a job."""
        summary = job.result_summary or {}
        return {
            "status": job.status.value,
            "total_rows": job.total_rows,
            "processed_rows": job.processed_rows,
            "failed_rows": job.failed_rows,
            "skipped_rows": job.skipped_rows,
            "elapsed_sec": summary.get("elapsed_seconds", 0),
            "rows_per_sec": summary.get("rows_per_second", 0),
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        }

    async def _compute_row_diff(self, job_a: Job, job_b: Job) -> RowDiff:
        """Compute row-level diff by comparing source_row_ids.

        If both jobs have JobRow records with source_row_id, compare them.
        Otherwise, use aggregate counts.
        """
        diff = RowDiff()

        # Try to compare by source_row_id
        a_rows = await self._get_row_ids(self._job_a_id)
        b_rows = await self._get_row_ids(self._job_b_id)

        if a_rows is not None and b_rows is not None:
            a_set = set(a_rows)
            b_set = set(b_rows)
            diff.added = len(b_set - a_set)
            diff.removed = len(a_set - b_set)
            diff.unchanged = len(a_set & b_set)
            # Changed detection would require data comparison — approximate
            diff.changed = 0
        else:
            # Fallback: aggregate comparison
            diff.added = max(0, job_b.processed_rows - job_a.processed_rows)
            diff.removed = max(0, job_a.processed_rows - job_b.processed_rows)
            diff.unchanged = min(job_a.processed_rows, job_b.processed_rows)

        return diff

    async def _get_row_ids(self, job_id: uuid.UUID) -> list[str] | None:
        """Get source_row_ids for a job. Returns None if no rows exist."""
        result = await self._session.execute(
            select(JobRow.source_row_id)
            .where(JobRow.job_id == job_id, JobRow.source_row_id.isnot(None))
            .limit(100_000)
        )
        rows = result.scalars().all()
        return list(rows) if rows else None

    @staticmethod
    def _compute_performance(job_a: Job, job_b: Job) -> PerformanceDiff:
        """Compare performance metrics between two jobs."""
        perf = PerformanceDiff()

        a_summary = job_a.result_summary or {}
        b_summary = job_b.result_summary or {}

        perf.job_a_elapsed = a_summary.get("elapsed_seconds", 0)
        perf.job_b_elapsed = b_summary.get("elapsed_seconds", 0)
        perf.job_a_rps = a_summary.get("rows_per_second", 0)
        perf.job_b_rps = b_summary.get("rows_per_second", 0)

        if perf.job_a_elapsed > 0:
            perf.speedup_percent = (
                (perf.job_a_elapsed - perf.job_b_elapsed) / perf.job_a_elapsed * 100
            )

        if job_a.total_rows > 0:
            perf.job_a_error_rate = (job_a.failed_rows / job_a.total_rows) * 100
        if job_b.total_rows > 0:
            perf.job_b_error_rate = (job_b.failed_rows / job_b.total_rows) * 100

        return perf

    async def _compare_error_types(self) -> dict[str, dict[str, int]]:
        """Compare error type distribution between two jobs."""
        a_errors = await self._get_error_counts(self._job_a_id)
        b_errors = await self._get_error_counts(self._job_b_id)

        all_types = set(a_errors.keys()) | set(b_errors.keys())
        return {
            error_type: {
                "job_a": a_errors.get(error_type, 0),
                "job_b": b_errors.get(error_type, 0),
                "diff": b_errors.get(error_type, 0) - a_errors.get(error_type, 0),
            }
            for error_type in sorted(all_types)
        }

    async def _get_error_counts(self, job_id: uuid.UUID) -> dict[str, int]:
        """Get error counts grouped by error_code for a job."""
        result = await self._session.execute(
            select(JobError.error_code, func.count())
            .where(JobError.job_id == job_id)
            .group_by(JobError.error_code)
        )
        return {row[0]: row[1] for row in result.all()}
