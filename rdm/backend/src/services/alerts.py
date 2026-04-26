"""Alerting rules service — configurable alerts for job failures, error rates, durations.

Supports email and webhook notification channels. Rules are evaluated
after each job completion or on a periodic schedule.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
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


class AlertCondition(enum.StrEnum):
    JOB_FAILED = "job_failed"
    ERROR_RATE_EXCEEDED = "error_rate_exceeded"
    DURATION_EXCEEDED = "duration_exceeded"
    ROWS_FAILED_EXCEEDED = "rows_failed_exceeded"
    CONSECUTIVE_FAILURES = "consecutive_failures"


class AlertChannel(enum.StrEnum):
    EMAIL = "email"
    WEBHOOK = "webhook"


class AlertSeverity(enum.StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


# ── Models ───────────────────────────────────────────────────────────────────


class AlertRule(UUIDMixin, TimestampMixin, Base):
    """A configurable alerting rule."""

    __tablename__ = "alert_rules"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id"), nullable=True, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )

    condition: Mapped[AlertCondition] = mapped_column(
        Enum(AlertCondition), nullable=False
    )
    threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    channel: Mapped[AlertChannel] = mapped_column(
        Enum(AlertChannel), nullable=False
    )
    severity: Mapped[AlertSeverity] = mapped_column(
        Enum(AlertSeverity), default=AlertSeverity.WARNING, nullable=False
    )
    channel_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<AlertRule {self.name} [{self.condition.value}]>"


class AlertEvent(UUIDMixin, TimestampMixin, Base):
    """Record of a triggered alert."""

    __tablename__ = "alert_events"

    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("alert_rules.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=True
    )
    severity: Mapped[AlertSeverity] = mapped_column(
        Enum(AlertSeverity), nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<AlertEvent rule={self.rule_id} [{self.severity.value}]>"


# ── CRUD for alert rules ────────────────────────────────────────────────────


async def create_alert_rule(
    session: AsyncSession,
    *,
    name: str,
    condition: AlertCondition,
    threshold: float,
    channel: AlertChannel,
    channel_config: dict[str, Any],
    created_by: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    description: str | None = None,
    severity: AlertSeverity = AlertSeverity.WARNING,
    cooldown_minutes: int = 30,
) -> AlertRule:
    """Create a new alerting rule."""
    rule = AlertRule(
        name=name,
        description=description,
        workspace_id=workspace_id,
        created_by=created_by,
        condition=condition,
        threshold=threshold,
        channel=channel,
        channel_config=channel_config,
        severity=severity,
        cooldown_minutes=cooldown_minutes,
    )
    session.add(rule)
    await session.flush()
    logger.info("alert_rule_created", rule_id=str(rule.id), name=name)
    return rule


async def update_alert_rule(
    session: AsyncSession,
    rule_id: uuid.UUID,
    **updates: Any,
) -> AlertRule | None:
    """Update fields on an existing alert rule."""
    result = await session.execute(select(AlertRule).where(AlertRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        return None

    allowed = {
        "name", "description", "condition", "threshold", "channel",
        "channel_config", "severity", "is_enabled", "cooldown_minutes",
    }
    for key, value in updates.items():
        if key in allowed:
            setattr(rule, key, value)

    await session.flush()
    return rule


async def delete_alert_rule(session: AsyncSession, rule_id: uuid.UUID) -> bool:
    """Delete an alert rule. Returns True if deleted."""
    result = await session.execute(select(AlertRule).where(AlertRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        return False
    await session.delete(rule)
    await session.flush()
    return True


async def list_alert_rules(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    is_enabled: bool | None = None,
) -> list[dict[str, Any]]:
    """List all alert rules, optionally filtered."""
    query = select(AlertRule).order_by(AlertRule.created_at.desc())
    if workspace_id:
        query = query.where(AlertRule.workspace_id == workspace_id)
    if is_enabled is not None:
        query = query.where(AlertRule.is_enabled == is_enabled)

    result = await session.execute(query)
    return [_serialize_rule(r) for r in result.scalars().all()]


async def get_alert_rule(
    session: AsyncSession, rule_id: uuid.UUID
) -> AlertRule | None:
    result = await session.execute(select(AlertRule).where(AlertRule.id == rule_id))
    return result.scalar_one_or_none()


# ── Alert evaluation ─────────────────────────────────────────────────────────


async def evaluate_alerts(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    job_status: str,
    error_rate: float,
    duration_ms: float,
    failed_rows: int,
) -> list[AlertEvent]:
    """Evaluate all enabled rules against a completed job. Returns triggered events."""
    rules_result = await session.execute(
        select(AlertRule).where(AlertRule.is_enabled == True)  # noqa: E712
    )
    rules = rules_result.scalars().all()
    triggered: list[AlertEvent] = []
    now = datetime.now(UTC)

    for rule in rules:
        # Check cooldown
        if rule.last_triggered_at:
            cooldown_delta = now - rule.last_triggered_at
            if cooldown_delta.total_seconds() < rule.cooldown_minutes * 60:
                continue

        should_fire = False
        message = ""

        if rule.condition == AlertCondition.JOB_FAILED and job_status == "failed":
            should_fire = True
            message = f"Job {job_id} failed."

        elif rule.condition == AlertCondition.ERROR_RATE_EXCEEDED and error_rate > rule.threshold:
            should_fire = True
            message = f"Error rate {error_rate:.2f}% exceeds threshold {rule.threshold}%."

        elif rule.condition == AlertCondition.DURATION_EXCEEDED and duration_ms > rule.threshold:
            should_fire = True
            message = f"Job duration {duration_ms:.0f}ms exceeds threshold {rule.threshold:.0f}ms."

        elif rule.condition == AlertCondition.ROWS_FAILED_EXCEEDED and failed_rows > rule.threshold:
            should_fire = True
            message = f"Failed rows ({failed_rows}) exceeds threshold ({int(rule.threshold)})."

        if should_fire:
            event = AlertEvent(
                rule_id=rule.id,
                job_id=job_id,
                severity=rule.severity,
                message=message,
                details={
                    "job_status": job_status,
                    "error_rate": error_rate,
                    "duration_ms": duration_ms,
                    "failed_rows": failed_rows,
                },
            )
            session.add(event)
            rule.last_triggered_at = now
            triggered.append(event)

            logger.warning(
                "alert_triggered",
                rule_id=str(rule.id),
                rule_name=rule.name,
                severity=rule.severity.value,
                message=message,
            )

    if triggered:
        await session.flush()

    return triggered


async def acknowledge_alert(
    session: AsyncSession,
    event_id: uuid.UUID,
    acknowledged_by: uuid.UUID,
) -> AlertEvent | None:
    """Mark an alert event as acknowledged."""
    result = await session.execute(select(AlertEvent).where(AlertEvent.id == event_id))
    event = result.scalar_one_or_none()
    if not event:
        return None

    event.acknowledged = True
    event.acknowledged_by = acknowledged_by
    event.acknowledged_at = datetime.now(UTC)
    await session.flush()
    return event


async def list_alert_events(
    session: AsyncSession,
    *,
    rule_id: uuid.UUID | None = None,
    acknowledged: bool | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """List alert events, paginated."""
    query = select(AlertEvent)
    if rule_id:
        query = query.where(AlertEvent.rule_id == rule_id)
    if acknowledged is not None:
        query = query.where(AlertEvent.acknowledged == acknowledged)

    count_q = select(func.count()).select_from(query.subquery())
    total = (await session.execute(count_q)).scalar() or 0

    offset = (page - 1) * page_size
    query = query.order_by(AlertEvent.created_at.desc()).offset(offset).limit(page_size)
    result = await session.execute(query)

    return {
        "items": [_serialize_event(e) for e in result.scalars().all()],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize_rule(rule: AlertRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "name": rule.name,
        "description": rule.description,
        "condition": rule.condition.value,
        "threshold": rule.threshold,
        "channel": rule.channel.value,
        "channel_config": rule.channel_config,
        "severity": rule.severity.value,
        "is_enabled": rule.is_enabled,
        "cooldown_minutes": rule.cooldown_minutes,
        "last_triggered_at": rule.last_triggered_at.isoformat() if rule.last_triggered_at else None,
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
    }


def _serialize_event(event: AlertEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "rule_id": str(event.rule_id),
        "job_id": str(event.job_id) if event.job_id else None,
        "severity": event.severity.value,
        "message": event.message,
        "details": event.details,
        "acknowledged": event.acknowledged,
        "acknowledged_by": str(event.acknowledged_by) if event.acknowledged_by else None,
        "acknowledged_at": event.acknowledged_at.isoformat() if event.acknowledged_at else None,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }
