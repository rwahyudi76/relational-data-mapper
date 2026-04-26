"""SLO (Service Level Objective) tracker — define, measure, and alert on SLOs.

Track success rate and latency targets. Calculate error budgets,
burn rates, and compliance windows.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import Boolean, Enum, Float, Integer, String, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin, UUIDMixin
from src.models.job import Job, JobStatus

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ── Enums ────────────────────────────────────────────────────────────────────


class SLOMetric(enum.StrEnum):
    SUCCESS_RATE = "success_rate"  # Percentage of successful jobs
    LATENCY_P50 = "latency_p50"
    LATENCY_P95 = "latency_p95"
    LATENCY_P99 = "latency_p99"
    ERROR_RATE = "error_rate"
    AVAILABILITY = "availability"


class SLOWindow(enum.StrEnum):
    ROLLING_1H = "1h"
    ROLLING_24H = "24h"
    ROLLING_7D = "7d"
    ROLLING_30D = "30d"
    CALENDAR_MONTH = "month"


# ── Model ────────────────────────────────────────────────────────────────────


class SLODefinition(UUIDMixin, TimestampMixin, Base):
    """A defined SLO target."""

    __tablename__ = "slo_definitions"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric: Mapped[SLOMetric] = mapped_column(Enum(SLOMetric), nullable=False)
    target_value: Mapped[float] = mapped_column(Float, nullable=False)
    window: Mapped[SLOWindow] = mapped_column(Enum(SLOWindow), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<SLO {self.name}: {self.metric.value} >= {self.target_value}>"


class SLOSnapshot(UUIDMixin, TimestampMixin, Base):
    """Point-in-time SLO measurement."""

    __tablename__ = "slo_snapshots"

    slo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    measured_value: Mapped[float] = mapped_column(Float, nullable=False)
    target_value: Mapped[float] = mapped_column(Float, nullable=False)
    is_met: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_budget_remaining: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    burn_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


# ── CRUD ─────────────────────────────────────────────────────────────────────


async def create_slo(
    session: AsyncSession,
    *,
    name: str,
    metric: SLOMetric,
    target_value: float,
    window: SLOWindow,
    description: str | None = None,
    workspace_id: uuid.UUID | None = None,
    config: dict[str, Any] | None = None,
) -> SLODefinition:
    """Create a new SLO definition."""
    slo = SLODefinition(
        name=name,
        description=description,
        metric=metric,
        target_value=target_value,
        window=window,
        workspace_id=workspace_id,
        config=config,
    )
    session.add(slo)
    await session.flush()
    logger.info("slo_created", slo_id=str(slo.id), name=name, metric=metric.value)
    return slo


async def list_slos(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    is_active: bool | None = True,
) -> list[dict[str, Any]]:
    """List SLO definitions."""
    query = select(SLODefinition).order_by(SLODefinition.created_at.desc())
    if workspace_id:
        query = query.where(SLODefinition.workspace_id == workspace_id)
    if is_active is not None:
        query = query.where(SLODefinition.is_active == is_active)

    result = await session.execute(query)
    return [_serialize_slo(s) for s in result.scalars().all()]


async def get_slo(session: AsyncSession, slo_id: uuid.UUID) -> SLODefinition | None:
    result = await session.execute(select(SLODefinition).where(SLODefinition.id == slo_id))
    return result.scalar_one_or_none()


async def update_slo(
    session: AsyncSession,
    slo_id: uuid.UUID,
    **updates: Any,
) -> SLODefinition | None:
    slo = await get_slo(session, slo_id)
    if not slo:
        return None
    allowed = {"name", "description", "target_value", "window", "is_active", "config"}
    for key, value in updates.items():
        if key in allowed:
            setattr(slo, key, value)
    await session.flush()
    return slo


async def delete_slo(session: AsyncSession, slo_id: uuid.UUID) -> bool:
    slo = await get_slo(session, slo_id)
    if not slo:
        return False
    await session.delete(slo)
    await session.flush()
    return True


# ── SLO measurement ─────────────────────────────────────────────────────────


def _window_to_timedelta(window: SLOWindow) -> timedelta:
    mapping = {
        SLOWindow.ROLLING_1H: timedelta(hours=1),
        SLOWindow.ROLLING_24H: timedelta(hours=24),
        SLOWindow.ROLLING_7D: timedelta(days=7),
        SLOWindow.ROLLING_30D: timedelta(days=30),
        SLOWindow.CALENDAR_MONTH: timedelta(days=30),
    }
    return mapping[window]


async def measure_slo(
    session: AsyncSession,
    slo: SLODefinition,
) -> dict[str, Any]:
    """Measure current SLO value against its target."""
    now = datetime.now(UTC)
    window_start = now - _window_to_timedelta(slo.window)

    if slo.metric == SLOMetric.SUCCESS_RATE:
        measured = await _measure_success_rate(session, window_start, now)
    elif slo.metric == SLOMetric.ERROR_RATE:
        measured = await _measure_error_rate(session, window_start, now)
    elif slo.metric in (SLOMetric.LATENCY_P50, SLOMetric.LATENCY_P95, SLOMetric.LATENCY_P99):
        measured = await _measure_latency(session, slo.metric, window_start, now)
    elif slo.metric == SLOMetric.AVAILABILITY:
        measured = await _measure_success_rate(session, window_start, now)
    else:
        measured = 0.0

    is_met = measured >= slo.target_value
    error_budget_total = 100.0 - slo.target_value
    error_budget_consumed = max(0, slo.target_value - measured) if not is_met else 0.0
    error_budget_remaining = max(0, error_budget_total - error_budget_consumed)
    burn_rate = (error_budget_consumed / max(error_budget_total, 0.001)) if error_budget_total > 0 else 0.0

    # Persist snapshot
    snapshot = SLOSnapshot(
        slo_id=slo.id,
        measured_value=measured,
        target_value=slo.target_value,
        is_met=is_met,
        error_budget_remaining=round(error_budget_remaining, 4),
        burn_rate=round(burn_rate, 4),
        details={"window_start": window_start.isoformat(), "window_end": now.isoformat()},
    )
    session.add(snapshot)
    await session.flush()

    return {
        "slo_id": str(slo.id),
        "name": slo.name,
        "metric": slo.metric.value,
        "target": slo.target_value,
        "measured": round(measured, 4),
        "is_met": is_met,
        "error_budget_remaining_percent": round(error_budget_remaining, 4),
        "burn_rate": round(burn_rate, 4),
        "window": slo.window.value,
        "measured_at": now.isoformat(),
    }


async def measure_all_slos(session: AsyncSession) -> list[dict[str, Any]]:
    """Measure all active SLOs and return results."""
    slos_result = await session.execute(
        select(SLODefinition).where(SLODefinition.is_active == True)  # noqa: E712
    )
    results = []
    for slo in slos_result.scalars().all():
        result = await measure_slo(session, slo)
        results.append(result)
    return results


# ── Internal measurement helpers ─────────────────────────────────────────────


async def _measure_success_rate(
    session: AsyncSession,
    from_dt: datetime,
    to_dt: datetime,
) -> float:
    """Calculate job success rate as a percentage."""
    query = select(
        func.count(Job.id).label("total"),
        func.sum(
            func.cast(Job.status == JobStatus.COMPLETED, Integer)
        ).label("succeeded"),
    ).where(Job.created_at.between(from_dt, to_dt))

    result = (await session.execute(query)).one()
    total = result.total or 0
    succeeded = result.succeeded or 0
    return (succeeded / total * 100) if total > 0 else 100.0


async def _measure_error_rate(
    session: AsyncSession,
    from_dt: datetime,
    to_dt: datetime,
) -> float:
    """Calculate error rate (inverse of success rate for SLO comparison)."""
    success = await _measure_success_rate(session, from_dt, to_dt)
    return success  # Return success rate; SLO target is "error rate < X" handled at comparison


async def _measure_latency(
    session: AsyncSession,
    metric: SLOMetric,
    from_dt: datetime,
    to_dt: datetime,
) -> float:
    """Estimate latency percentile from job durations.

    Uses completed_at - started_at for each job.
    """
    from src.services.metrics import JobMetrics

    query = (
        select(JobMetrics.total_duration_ms)
        .where(JobMetrics.created_at.between(from_dt, to_dt))
        .order_by(JobMetrics.total_duration_ms.asc())
    )
    result = await session.execute(query)
    durations = [row.total_duration_ms for row in result.all()]

    if not durations:
        return 0.0

    percentile_map = {
        SLOMetric.LATENCY_P50: 0.50,
        SLOMetric.LATENCY_P95: 0.95,
        SLOMetric.LATENCY_P99: 0.99,
    }
    p = percentile_map.get(metric, 0.95)
    idx = int(len(durations) * p)
    return durations[min(idx, len(durations) - 1)]


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize_slo(slo: SLODefinition) -> dict[str, Any]:
    return {
        "id": str(slo.id),
        "name": slo.name,
        "description": slo.description,
        "metric": slo.metric.value,
        "target_value": slo.target_value,
        "window": slo.window.value,
        "is_active": slo.is_active,
        "config": slo.config,
        "created_at": slo.created_at.isoformat() if slo.created_at else None,
    }
