"""Impact Analyzer — estimates execution impact before running a job.

Provides: rows affected per table, estimated DB size increase,
estimated duration based on historical job data.

Usage:
    analyzer = ImpactAnalyzer(session, mapping, source_data)
    report = await analyzer.analyze()
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select, text

from src.models.job import Job, JobStatus

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.mapping import Mapping

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class TableImpact:
    """Impact on a single table."""

    table_name: str
    rows_to_insert: int = 0
    rows_to_update: int = 0
    rows_to_delete: int = 0
    current_row_count: int | None = None
    estimated_new_row_count: int | None = None
    estimated_size_increase_bytes: int = 0
    estimated_size_increase_mb: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "table_name": self.table_name,
            "rows_to_insert": self.rows_to_insert,
            "rows_to_update": self.rows_to_update,
            "rows_to_delete": self.rows_to_delete,
            "current_row_count": self.current_row_count,
            "estimated_new_row_count": self.estimated_new_row_count,
            "estimated_size_increase_bytes": self.estimated_size_increase_bytes,
            "estimated_size_increase_mb": round(self.estimated_size_increase_mb, 3),
        }


@dataclass
class DurationEstimate:
    """Estimated duration in seconds."""

    optimistic: float = 0.0
    expected: float = 0.0
    pessimistic: float = 0.0
    based_on_history: bool = False
    historical_jobs_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "optimistic_seconds": round(self.optimistic, 2),
            "expected_seconds": round(self.expected, 2),
            "pessimistic_seconds": round(self.pessimistic, 2),
            "based_on_history": self.based_on_history,
            "historical_jobs_count": self.historical_jobs_count,
        }


@dataclass
class ImpactReport:
    """Complete impact analysis report."""

    tables: list[TableImpact] = field(default_factory=list)
    total_rows_affected: int = 0
    total_estimated_size_increase_mb: float = 0.0
    duration: DurationEstimate = field(default_factory=DurationEstimate)
    risk_level: str = "low"  # low, medium, high, critical
    warnings: list[str] = field(default_factory=list)
    analysis_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tables": [t.to_dict() for t in self.tables],
            "total_rows_affected": self.total_rows_affected,
            "total_estimated_size_increase_mb": round(
                self.total_estimated_size_increase_mb, 3
            ),
            "duration": self.duration.to_dict(),
            "risk_level": self.risk_level,
            "warnings": self.warnings,
            "analysis_time_ms": round(self.analysis_time_ms, 2),
        }


# ── Impact Analyzer ──────────────────────────────────────────────────────


class ImpactAnalyzer:
    """Analyzes the impact of a mapping execution before running it."""

    # Average bytes per row estimate (used when actual size unknown)
    _AVG_BYTES_PER_ROW = 512

    # Default rows per second assumption
    _DEFAULT_ROWS_PER_SEC = 800.0

    # Risk thresholds
    _RISK_THRESHOLDS = {
        "low": 10_000,
        "medium": 100_000,
        "high": 1_000_000,
        "critical": 10_000_000,
    }

    def __init__(
        self,
        session: AsyncSession,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        *,
        target_connection: Any = None,
    ) -> None:
        self._session = session
        self._mapping = mapping
        self._source_data = source_data
        self._target_conn = target_connection

    async def analyze(self) -> ImpactReport:
        """Run full impact analysis."""
        start = time.monotonic()
        report = ImpactReport()

        total_rows = len(self._source_data)
        report.total_rows_affected = total_rows

        # Table impact
        table_impact = await self._analyze_table_impact()
        report.tables.append(table_impact)

        # Size estimate
        report.total_estimated_size_increase_mb = table_impact.estimated_size_increase_mb

        # Duration estimate
        report.duration = await self._estimate_duration(total_rows)

        # Risk assessment
        report.risk_level = self._assess_risk(total_rows)

        # Warnings
        report.warnings = self._generate_warnings(total_rows, table_impact)

        report.analysis_time_ms = (time.monotonic() - start) * 1000
        return report

    async def _analyze_table_impact(self) -> TableImpact:
        """Analyze impact on the target table."""
        target_table = self._mapping.target_table
        total_rows = len(self._source_data)

        impact = TableImpact(
            table_name=target_table,
            rows_to_insert=total_rows,
        )

        # Try to get current row count from target DB
        try:
            result = await self._session.execute(
                text(f'SELECT COUNT(*) FROM "{target_table}"')
            )
            row = result.scalar()
            if row is not None:
                impact.current_row_count = int(row)
                impact.estimated_new_row_count = impact.current_row_count + total_rows
        except Exception:
            # Target table might not exist yet or we don't have access
            impact.estimated_new_row_count = total_rows

        # Estimate size increase
        avg_row_size = self._estimate_avg_row_size()
        impact.estimated_size_increase_bytes = total_rows * avg_row_size
        impact.estimated_size_increase_mb = impact.estimated_size_increase_bytes / (
            1024 * 1024
        )

        return impact

    async def _estimate_duration(self, total_rows: int) -> DurationEstimate:
        """Estimate execution duration based on historical data."""
        estimate = DurationEstimate()

        # Try to find historical jobs for the same mapping
        try:
            stmt = (
                select(Job)
                .where(
                    Job.mapping_id == self._mapping.id,
                    Job.status == JobStatus.COMPLETED,
                )
                .order_by(Job.completed_at.desc())
                .limit(10)
            )
            result = await self._session.execute(stmt)
            historical_jobs = result.scalars().all()

            if historical_jobs:
                # Calculate rows per second from historical data
                rates: list[float] = []
                for job in historical_jobs:
                    if (
                        job.started_at
                        and job.completed_at
                        and job.total_rows > 0
                    ):
                        duration = (job.completed_at - job.started_at).total_seconds()
                        if duration > 0:
                            rates.append(job.total_rows / duration)

                if rates:
                    avg_rate = sum(rates) / len(rates)
                    min_rate = min(rates)
                    max_rate = max(rates)

                    estimate.optimistic = total_rows / max_rate if max_rate > 0 else 0
                    estimate.expected = total_rows / avg_rate if avg_rate > 0 else 0
                    estimate.pessimistic = total_rows / min_rate if min_rate > 0 else 0
                    estimate.based_on_history = True
                    estimate.historical_jobs_count = len(rates)
                    return estimate

        except Exception as exc:
            logger.debug("historical_job_query_failed", error=str(exc))

        # Fallback: use default rate
        base_duration = total_rows / self._DEFAULT_ROWS_PER_SEC
        estimate.optimistic = base_duration * 0.6
        estimate.expected = base_duration
        estimate.pessimistic = base_duration * 2.0

        return estimate

    def _estimate_avg_row_size(self) -> int:
        """Estimate average row size in bytes from source data."""
        if not self._source_data:
            return self._AVG_BYTES_PER_ROW

        # Sample first 100 rows
        sample = self._source_data[:100]
        total_size = 0

        for row in sample:
            row_size = 0
            for value in row.values():
                if value is None:
                    row_size += 4  # NULL marker
                elif isinstance(value, (int, float, bool)):
                    row_size += 8
                elif isinstance(value, str):
                    row_size += len(value.encode("utf-8", errors="replace"))
                else:
                    row_size += len(str(value))
            # Add ~20% for index overhead
            total_size += int(row_size * 1.2)

        return total_size // len(sample) if sample else self._AVG_BYTES_PER_ROW

    def _assess_risk(self, total_rows: int) -> str:
        """Assess risk level based on row count."""
        if total_rows >= self._RISK_THRESHOLDS["critical"]:
            return "critical"
        if total_rows >= self._RISK_THRESHOLDS["high"]:
            return "high"
        if total_rows >= self._RISK_THRESHOLDS["medium"]:
            return "medium"
        return "low"

    def _generate_warnings(
        self, total_rows: int, table_impact: TableImpact
    ) -> list[str]:
        """Generate warnings for the impact report."""
        warnings: list[str] = []

        if total_rows > 100_000:
            warnings.append(
                f"Large import: {total_rows:,} rows. "
                f"Consider running in batches or during off-peak hours."
            )

        if table_impact.estimated_size_increase_mb > 100:
            warnings.append(
                f"Estimated size increase: {table_impact.estimated_size_increase_mb:.1f} MB. "
                f"Ensure sufficient disk space."
            )

        if (
            table_impact.current_row_count
            and total_rows > table_impact.current_row_count
        ):
            warnings.append(
                f"Import ({total_rows:,} rows) is larger than current table "
                f"({table_impact.current_row_count:,} rows). "
                f"This will more than double the table size."
            )

        if total_rows > 1_000_000:
            warnings.append(
                "Consider creating a rollback plan before execution. "
                "Large imports are difficult to undo manually."
            )

        return warnings
