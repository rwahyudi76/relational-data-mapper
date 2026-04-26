"""Cloud cost dashboard service — track and report infrastructure costs.

Monitors compute, database, Redis, storage, and AI token costs.
Supports budget alerts when spending approaches thresholds.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    String,
    Text,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ── Enums ────────────────────────────────────────────────────────────────────


class CostCategory(enum.StrEnum):
    COMPUTE = "compute"
    DATABASE = "database"
    REDIS = "redis"
    STORAGE = "storage"
    AI_TOKENS = "ai_tokens"
    NETWORK = "network"
    OTHER = "other"


# ── Models ───────────────────────────────────────────────────────────────────


class CostEntry(UUIDMixin, TimestampMixin, Base):
    """Individual cost record."""

    __tablename__ = "cost_entries"

    category: Mapped[CostCategory] = mapped_column(Enum(CostCategory), nullable=False, index=True)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<CostEntry {self.category.value} ${self.amount_usd:.4f}>"


class BudgetAlert(UUIDMixin, TimestampMixin, Base):
    """Budget threshold with alerting."""

    __tablename__ = "budget_alerts"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[CostCategory | None] = mapped_column(
        Enum(CostCategory), nullable=True
    )  # None = all categories
    monthly_budget_usd: Mapped[float] = mapped_column(Float, nullable=False)
    warning_threshold_percent: Mapped[float] = mapped_column(Float, default=80.0, nullable=False)
    critical_threshold_percent: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    notification_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<BudgetAlert {self.name} ${self.monthly_budget_usd}/mo>"


# ── Cost recording ───────────────────────────────────────────────────────────


async def record_cost(
    session: AsyncSession,
    *,
    category: CostCategory,
    amount_usd: float,
    period_start: datetime,
    period_end: datetime,
    description: str | None = None,
    resource_id: str | None = None,
    workspace_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> CostEntry:
    """Record a cost entry."""
    entry = CostEntry(
        category=category,
        amount_usd=amount_usd,
        description=description,
        resource_id=resource_id,
        workspace_id=workspace_id,
        job_id=job_id,
        period_start=period_start,
        period_end=period_end,
        details=details,
    )
    session.add(entry)
    await session.flush()
    logger.info(
        "cost_recorded",
        category=category.value,
        amount=amount_usd,
        resource_id=resource_id,
    )
    return entry


# ── Cost queries ─────────────────────────────────────────────────────────────


async def get_cost_summary(
    session: AsyncSession,
    *,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    workspace_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Total costs by category for a time period."""
    now = datetime.now(UTC)
    if not from_date:
        from_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if not to_date:
        to_date = now

    query = (
        select(
            CostEntry.category,
            func.sum(CostEntry.amount_usd).label("total"),
            func.count(CostEntry.id).label("entries"),
        )
        .where(CostEntry.period_start >= from_date, CostEntry.period_end <= to_date)
        .group_by(CostEntry.category)
    )

    if workspace_id:
        query = query.where(CostEntry.workspace_id == workspace_id)

    result = await session.execute(query)
    breakdown = {}
    grand_total = 0.0

    for row in result.all():
        total = round(row.total or 0, 6)
        breakdown[row.category.value] = {
            "total_usd": total,
            "entries": row.entries,
        }
        grand_total += total

    return {
        "period": {"from": from_date.isoformat(), "to": to_date.isoformat()},
        "grand_total_usd": round(grand_total, 6),
        "breakdown": breakdown,
    }


async def get_cost_trend(
    session: AsyncSession,
    *,
    days: int = 30,
    category: CostCategory | None = None,
) -> list[dict[str, Any]]:
    """Daily cost trend for the last N days."""
    from_date = datetime.now(UTC) - timedelta(days=days)
    bucket = func.date_trunc("day", CostEntry.period_start).label("day")

    query = (
        select(bucket, func.sum(CostEntry.amount_usd).label("total"))
        .where(CostEntry.period_start >= from_date)
        .group_by(bucket)
        .order_by(bucket)
    )

    if category:
        query = query.where(CostEntry.category == category)

    result = await session.execute(query)
    return [
        {"date": row.day.isoformat() if row.day else None, "total_usd": round(row.total or 0, 6)}
        for row in result.all()
    ]


# ── Budget alerts ────────────────────────────────────────────────────────────


async def create_budget_alert(
    session: AsyncSession,
    *,
    name: str,
    monthly_budget_usd: float,
    category: CostCategory | None = None,
    warning_threshold_percent: float = 80.0,
    critical_threshold_percent: float = 100.0,
    workspace_id: uuid.UUID | None = None,
    notification_config: dict[str, Any] | None = None,
) -> BudgetAlert:
    """Create a budget alert."""
    alert = BudgetAlert(
        name=name,
        category=category,
        monthly_budget_usd=monthly_budget_usd,
        warning_threshold_percent=warning_threshold_percent,
        critical_threshold_percent=critical_threshold_percent,
        workspace_id=workspace_id,
        notification_config=notification_config,
    )
    session.add(alert)
    await session.flush()
    return alert


async def check_budget_alerts(
    session: AsyncSession,
) -> list[dict[str, Any]]:
    """Evaluate all active budget alerts against current month spend."""
    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    alerts_result = await session.execute(
        select(BudgetAlert).where(BudgetAlert.is_enabled == True)  # noqa: E712
    )
    alerts = alerts_result.scalars().all()
    triggered = []

    for alert in alerts:
        # Get current month spend for this category
        spend_q = select(func.sum(CostEntry.amount_usd)).where(
            CostEntry.period_start >= month_start
        )
        if alert.category:
            spend_q = spend_q.where(CostEntry.category == alert.category)
        if alert.workspace_id:
            spend_q = spend_q.where(CostEntry.workspace_id == alert.workspace_id)

        current_spend = (await session.execute(spend_q)).scalar() or 0.0
        usage_pct = (current_spend / alert.monthly_budget_usd * 100) if alert.monthly_budget_usd > 0 else 0

        status = "ok"
        if usage_pct >= alert.critical_threshold_percent:
            status = "critical"
        elif usage_pct >= alert.warning_threshold_percent:
            status = "warning"

        if status != "ok":
            triggered.append({
                "alert_id": str(alert.id),
                "name": alert.name,
                "category": alert.category.value if alert.category else "all",
                "budget_usd": alert.monthly_budget_usd,
                "current_spend_usd": round(current_spend, 6),
                "usage_percent": round(usage_pct, 2),
                "status": status,
            })

    return triggered


async def list_budget_alerts(
    session: AsyncSession,
    workspace_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """List all budget alerts."""
    query = select(BudgetAlert).order_by(BudgetAlert.created_at.desc())
    if workspace_id:
        query = query.where(BudgetAlert.workspace_id == workspace_id)

    result = await session.execute(query)
    return [
        {
            "id": str(a.id),
            "name": a.name,
            "category": a.category.value if a.category else None,
            "monthly_budget_usd": a.monthly_budget_usd,
            "warning_threshold_percent": a.warning_threshold_percent,
            "critical_threshold_percent": a.critical_threshold_percent,
            "is_enabled": a.is_enabled,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in result.scalars().all()
    ]
