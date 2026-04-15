"""Performance metrics service — per-job timing and Prometheus-compatible export.

Tracks: total_duration, rows_per_second, avg_batch_time, and breakdowns
for read_time, transform_time, db_write_time.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, UUIDMixin, TimestampMixin

logger = structlog.get_logger(__name__)


# ── In-memory counters for Prometheus /metrics ───────────────────────────────

_counters: dict[str, float] = defaultdict(float)
_histograms: dict[str, list[float]] = defaultdict(list)
_gauges: dict[str, float] = defaultdict(float)


def inc_counter(name: str, value: float = 1.0, labels: dict[str, str] | None = None) -> None:
    """Increment a counter metric."""
    key = _metric_key(name, labels)
    _counters[key] += value


def set_gauge(name: str, value: float, labels: dict[str, str] | None = None) -> None:
    """Set a gauge metric to a specific value."""
    key = _metric_key(name, labels)
    _gauges[key] = value


def observe_histogram(name: str, value: float, labels: dict[str, str] | None = None) -> None:
    """Record an observation in a histogram."""
    key = _metric_key(name, labels)
    _histograms[key].append(value)


def _metric_key(name: str, labels: dict[str, str] | None) -> str:
    if not labels:
        return name
    label_str = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    return f"{name}{{{label_str}}}"


# ── Model ────────────────────────────────────────────────────────────────────


class JobMetrics(UUIDMixin, TimestampMixin, Base):
    """Persisted performance metrics for a completed job."""

    __tablename__ = "job_metrics"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, unique=True, index=True
    )
    total_duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rows_per_second: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_rows_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_batch_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # Phase breakdowns
    read_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    transform_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    db_write_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    validation_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # Extended details
    batch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<JobMetrics job={self.job_id} duration={self.total_duration_ms}ms>"


# ── Timing context manager ───────────────────────────────────────────────────


class StopWatch:
    """Accumulating timer for measuring phase durations."""

    def __init__(self) -> None:
        self._timings: dict[str, float] = defaultdict(float)
        self._start: float | None = None
        self._current_phase: str | None = None

    def start_phase(self, phase: str) -> None:
        """Begin timing a named phase."""
        self._current_phase = phase
        self._start = time.perf_counter()

    def stop_phase(self) -> float:
        """Stop timing the current phase and return elapsed ms."""
        if self._start is None or self._current_phase is None:
            return 0.0
        elapsed = (time.perf_counter() - self._start) * 1000
        self._timings[self._current_phase] += elapsed
        self._start = None
        self._current_phase = None
        return elapsed

    @property
    def timings(self) -> dict[str, float]:
        return dict(self._timings)


# ── Service functions ────────────────────────────────────────────────────────


async def record_job_metrics(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    total_duration_ms: float,
    total_rows_processed: int,
    read_time_ms: float = 0.0,
    transform_time_ms: float = 0.0,
    db_write_time_ms: float = 0.0,
    validation_time_ms: float = 0.0,
    batch_count: int = 0,
    error_count: int = 0,
    retry_count: int = 0,
    details: dict[str, Any] | None = None,
) -> JobMetrics:
    """Persist metrics for a completed job."""
    rows_per_second = (
        (total_rows_processed / (total_duration_ms / 1000))
        if total_duration_ms > 0
        else 0.0
    )
    avg_batch_time = (
        (total_duration_ms / batch_count) if batch_count > 0 else total_duration_ms
    )

    metrics = JobMetrics(
        job_id=job_id,
        total_duration_ms=total_duration_ms,
        rows_per_second=round(rows_per_second, 2),
        total_rows_processed=total_rows_processed,
        avg_batch_time_ms=round(avg_batch_time, 2),
        read_time_ms=read_time_ms,
        transform_time_ms=transform_time_ms,
        db_write_time_ms=db_write_time_ms,
        validation_time_ms=validation_time_ms,
        batch_count=batch_count,
        error_count=error_count,
        retry_count=retry_count,
        details=details,
    )
    session.add(metrics)
    await session.flush()

    # Update Prometheus counters
    inc_counter("rdm_jobs_total")
    inc_counter("rdm_rows_processed_total", value=total_rows_processed)
    observe_histogram("rdm_job_duration_seconds", total_duration_ms / 1000)

    logger.info(
        "job_metrics_recorded",
        job_id=str(job_id),
        duration_ms=total_duration_ms,
        rows_per_second=rows_per_second,
    )
    return metrics


async def get_job_metrics(
    session: AsyncSession,
    job_id: uuid.UUID,
) -> JobMetrics | None:
    """Fetch metrics for a specific job."""
    result = await session.execute(
        select(JobMetrics).where(JobMetrics.job_id == job_id)
    )
    return result.scalar_one_or_none()


async def get_metrics_summary(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> dict[str, Any]:
    """Aggregate metrics across jobs within a time range."""
    query = select(
        func.count(JobMetrics.id).label("total_jobs"),
        func.sum(JobMetrics.total_rows_processed).label("total_rows"),
        func.avg(JobMetrics.total_duration_ms).label("avg_duration_ms"),
        func.avg(JobMetrics.rows_per_second).label("avg_rows_per_second"),
        func.max(JobMetrics.total_duration_ms).label("max_duration_ms"),
        func.min(JobMetrics.total_duration_ms).label("min_duration_ms"),
        func.sum(JobMetrics.error_count).label("total_errors"),
    )

    if from_date:
        query = query.where(JobMetrics.created_at >= from_date)
    if to_date:
        query = query.where(JobMetrics.created_at <= to_date)

    result = (await session.execute(query)).one()
    return {
        "total_jobs": result.total_jobs or 0,
        "total_rows": result.total_rows or 0,
        "avg_duration_ms": round(result.avg_duration_ms or 0, 2),
        "avg_rows_per_second": round(result.avg_rows_per_second or 0, 2),
        "max_duration_ms": round(result.max_duration_ms or 0, 2),
        "min_duration_ms": round(result.min_duration_ms or 0, 2),
        "total_errors": result.total_errors or 0,
    }


# ── Prometheus export ────────────────────────────────────────────────────────


def export_prometheus_metrics() -> str:
    """Render all metrics in Prometheus text exposition format."""
    lines: list[str] = []

    # Counters
    for key, value in sorted(_counters.items()):
        lines.append(f"# TYPE {key.split('{')[0]} counter")
        lines.append(f"{key} {value}")

    # Gauges
    for key, value in sorted(_gauges.items()):
        lines.append(f"# TYPE {key.split('{')[0]} gauge")
        lines.append(f"{key} {value}")

    # Histograms (simplified: count + sum)
    for key, values in sorted(_histograms.items()):
        base = key.split("{")[0]
        lines.append(f"# TYPE {base} summary")
        lines.append(f"{key}_count {len(values)}")
        lines.append(f"{key}_sum {sum(values):.6f}")
        if values:
            sorted_v = sorted(values)
            lines.append(f'{key}{{quantile="0.5"}} {sorted_v[len(sorted_v) // 2]:.6f}')
            lines.append(f'{key}{{quantile="0.9"}} {sorted_v[int(len(sorted_v) * 0.9)]:.6f}')
            lines.append(f'{key}{{quantile="0.99"}} {sorted_v[int(len(sorted_v) * 0.99)]:.6f}')

    return "\n".join(lines) + "\n"
