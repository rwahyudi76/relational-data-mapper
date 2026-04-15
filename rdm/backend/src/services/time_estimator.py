"""Time Estimator — predicts job execution duration.

Estimates based on row count, mapping complexity, transformation chain
length, and historical job performance data.

Usage:
    estimator = TimeEstimator(session)
    estimate = await estimator.estimate(mapping_id, row_count=50000)
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.job import Job, JobStatus
from src.models.mapping import Mapping

logger = structlog.get_logger(__name__)


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class TimeEstimate:
    """Three-point time estimate with supporting metadata."""

    optimistic_seconds: float = 0.0
    expected_seconds: float = 0.0
    pessimistic_seconds: float = 0.0

    optimistic_display: str = ""
    expected_display: str = ""
    pessimistic_display: str = ""

    row_count: int = 0
    complexity_score: float = 1.0
    estimated_rows_per_second: float = 0.0
    based_on_historical_data: bool = False
    historical_jobs_analyzed: int = 0
    confidence: str = "low"  # low, medium, high
    factors: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "optimistic_seconds": round(self.optimistic_seconds, 2),
            "expected_seconds": round(self.expected_seconds, 2),
            "pessimistic_seconds": round(self.pessimistic_seconds, 2),
            "optimistic_display": self.optimistic_display,
            "expected_display": self.expected_display,
            "pessimistic_display": self.pessimistic_display,
            "row_count": self.row_count,
            "complexity_score": round(self.complexity_score, 2),
            "estimated_rows_per_second": round(self.estimated_rows_per_second, 2),
            "based_on_historical_data": self.based_on_historical_data,
            "historical_jobs_analyzed": self.historical_jobs_analyzed,
            "confidence": self.confidence,
            "factors": self.factors,
        }


# ── Time Estimator ───────────────────────────────────────────────────────


class TimeEstimator:
    """Estimates job execution duration using historical data and heuristics."""

    # Base performance assumptions
    _BASE_ROWS_PER_SEC = 1000.0
    _MIN_ROWS_PER_SEC = 50.0

    # Complexity multipliers
    _COMPLEXITY_FACTORS = {
        "transformation_per_rule": 0.05,
        "fk_resolution": 0.15,
        "upsert_mode": 0.10,
        "large_text_columns": 0.08,
        "many_columns": 0.02,  # per column above 10
    }

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def estimate(
        self,
        mapping_id: Any,
        row_count: int,
        *,
        num_transformations: int = 0,
        num_fk_columns: int = 0,
        is_upsert: bool = False,
        num_columns: int = 0,
        has_large_text: bool = False,
    ) -> TimeEstimate:
        """Generate a three-point time estimate."""
        result = TimeEstimate(row_count=row_count)

        # Calculate complexity score
        complexity = 1.0
        factors: list[dict[str, Any]] = []

        if num_transformations > 0:
            mult = num_transformations * self._COMPLEXITY_FACTORS["transformation_per_rule"]
            complexity += mult
            factors.append({
                "name": "transformations",
                "count": num_transformations,
                "multiplier": round(1 + mult, 2),
            })

        if num_fk_columns > 0:
            mult = num_fk_columns * self._COMPLEXITY_FACTORS["fk_resolution"]
            complexity += mult
            factors.append({
                "name": "fk_resolution",
                "count": num_fk_columns,
                "multiplier": round(1 + mult, 2),
            })

        if is_upsert:
            mult = self._COMPLEXITY_FACTORS["upsert_mode"]
            complexity += mult
            factors.append({
                "name": "upsert_mode",
                "enabled": True,
                "multiplier": round(1 + mult, 2),
            })

        if has_large_text:
            mult = self._COMPLEXITY_FACTORS["large_text_columns"]
            complexity += mult
            factors.append({
                "name": "large_text_columns",
                "enabled": True,
                "multiplier": round(1 + mult, 2),
            })

        if num_columns > 10:
            extra = num_columns - 10
            mult = extra * self._COMPLEXITY_FACTORS["many_columns"]
            complexity += mult
            factors.append({
                "name": "column_count",
                "count": num_columns,
                "extra_above_10": extra,
                "multiplier": round(1 + mult, 2),
            })

        result.complexity_score = complexity
        result.factors = factors

        # Try historical data
        hist_rate = await self._get_historical_rate(mapping_id)

        if hist_rate is not None:
            base_rate = hist_rate
            result.based_on_historical_data = True
            result.confidence = "high" if result.historical_jobs_analyzed >= 5 else "medium"
        else:
            base_rate = self._BASE_ROWS_PER_SEC
            result.confidence = "low"

        # Adjust rate by complexity
        adjusted_rate = max(base_rate / complexity, self._MIN_ROWS_PER_SEC)
        result.estimated_rows_per_second = adjusted_rate

        # Three-point estimate (PERT-like)
        base_time = row_count / adjusted_rate
        result.optimistic_seconds = base_time * 0.6
        result.expected_seconds = base_time
        result.pessimistic_seconds = base_time * 2.5

        # Human-readable displays
        result.optimistic_display = self._format_duration(result.optimistic_seconds)
        result.expected_display = self._format_duration(result.expected_seconds)
        result.pessimistic_display = self._format_duration(result.pessimistic_seconds)

        return result

    async def _get_historical_rate(self, mapping_id: Any) -> float | None:
        """Get average rows/second from completed historical jobs."""
        try:
            stmt = (
                select(Job)
                .where(
                    Job.mapping_id == mapping_id,
                    Job.status == JobStatus.COMPLETED,
                    Job.total_rows > 0,
                    Job.started_at.isnot(None),
                    Job.completed_at.isnot(None),
                )
                .order_by(Job.completed_at.desc())
                .limit(20)
            )
            result = await self._session.execute(stmt)
            jobs = result.scalars().all()

            if not jobs:
                return None

            rates: list[float] = []
            for job in jobs:
                duration = (job.completed_at - job.started_at).total_seconds()
                if duration > 0:
                    rates.append(job.total_rows / duration)

            if not rates:
                return None

            # Use trimmed mean (remove outliers)
            rates.sort()
            if len(rates) > 4:
                rates = rates[1:-1]  # Trim top and bottom

            avg_rate = sum(rates) / len(rates)
            return avg_rate

        except Exception as exc:
            logger.debug("historical_rate_query_failed", error=str(exc))
            return None

    @staticmethod
    def _format_duration(seconds: float) -> str:
        """Format duration in human-readable form."""
        if seconds < 1:
            return f"{seconds * 1000:.0f}ms"
        if seconds < 60:
            return f"{seconds:.1f}s"
        if seconds < 3600:
            minutes = int(seconds // 60)
            secs = int(seconds % 60)
            return f"{minutes}m {secs}s"
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m"
