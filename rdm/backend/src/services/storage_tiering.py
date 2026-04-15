"""Storage tiering service — hot/warm/cold data lifecycle management.

Automatically migrates data between storage tiers based on access
patterns and configurable policies.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import Boolean, DateTime, Enum, Float, Integer, String, Text, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, UUIDMixin, TimestampMixin

logger = structlog.get_logger(__name__)


# ── Enums ────────────────────────────────────────────────────────────────────


class StorageTier(str, enum.Enum):
    HOT = "hot"      # Active data, fast access (SSD, primary DB)
    WARM = "warm"    # Recent data, moderate access (secondary storage)
    COLD = "cold"    # Archive data, infrequent access (S3/Glacier)


# ── Models ───────────────────────────────────────────────────────────────────


class TieringPolicy(UUIDMixin, TimestampMixin, Base):
    """Configuration for automatic data tiering."""

    __tablename__ = "tiering_policies"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    hot_to_warm_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    warm_to_cold_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<TieringPolicy {self.name} hot>{self.hot_to_warm_days}d>warm>{self.warm_to_cold_days}d>cold>"


class TieringRecord(UUIDMixin, TimestampMixin, Base):
    """Record of a data tier transition."""

    __tablename__ = "tiering_records"

    resource_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    previous_tier: Mapped[StorageTier] = mapped_column(Enum(StorageTier), nullable=False)
    new_tier: Mapped[StorageTier] = mapped_column(Enum(StorageTier), nullable=False)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<TieringRecord {self.resource_type}/{self.resource_id} {self.previous_tier.value}->{self.new_tier.value}>"


# ── CRUD ─────────────────────────────────────────────────────────────────────


async def create_policy(
    session: AsyncSession,
    *,
    name: str,
    resource_type: str,
    hot_to_warm_days: int = 30,
    warm_to_cold_days: int = 90,
    workspace_id: uuid.UUID | None = None,
    config: dict[str, Any] | None = None,
) -> TieringPolicy:
    """Create a new tiering policy."""
    policy = TieringPolicy(
        name=name,
        resource_type=resource_type,
        hot_to_warm_days=hot_to_warm_days,
        warm_to_cold_days=warm_to_cold_days,
        workspace_id=workspace_id,
        config=config,
    )
    session.add(policy)
    await session.flush()
    logger.info("tiering_policy_created", policy_id=str(policy.id), name=name)
    return policy


async def list_policies(
    session: AsyncSession,
    workspace_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """List tiering policies."""
    query = select(TieringPolicy).order_by(TieringPolicy.created_at.desc())
    if workspace_id:
        query = query.where(TieringPolicy.workspace_id == workspace_id)

    result = await session.execute(query)
    return [_serialize_policy(p) for p in result.scalars().all()]


async def update_policy(
    session: AsyncSession,
    policy_id: uuid.UUID,
    **updates: Any,
) -> TieringPolicy | None:
    result = await session.execute(select(TieringPolicy).where(TieringPolicy.id == policy_id))
    policy = result.scalar_one_or_none()
    if not policy:
        return None

    allowed = {"name", "hot_to_warm_days", "warm_to_cold_days", "is_enabled", "config"}
    for key, value in updates.items():
        if key in allowed:
            setattr(policy, key, value)
    await session.flush()
    return policy


async def delete_policy(session: AsyncSession, policy_id: uuid.UUID) -> bool:
    result = await session.execute(select(TieringPolicy).where(TieringPolicy.id == policy_id))
    policy = result.scalar_one_or_none()
    if not policy:
        return False
    await session.delete(policy)
    await session.flush()
    return True


# ── Tier evaluation ──────────────────────────────────────────────────────────


def evaluate_tier(
    last_accessed: datetime,
    *,
    hot_to_warm_days: int = 30,
    warm_to_cold_days: int = 90,
) -> StorageTier:
    """Determine the appropriate tier based on last access date."""
    now = datetime.now(timezone.utc)
    age_days = (now - last_accessed).days

    if age_days <= hot_to_warm_days:
        return StorageTier.HOT
    elif age_days <= warm_to_cold_days:
        return StorageTier.WARM
    else:
        return StorageTier.COLD


async def record_tier_transition(
    session: AsyncSession,
    *,
    resource_type: str,
    resource_id: str,
    previous_tier: StorageTier,
    new_tier: StorageTier,
    policy_id: uuid.UUID | None = None,
    size_bytes: int = 0,
    details: dict[str, Any] | None = None,
) -> TieringRecord:
    """Record a storage tier transition."""
    record = TieringRecord(
        resource_type=resource_type,
        resource_id=resource_id,
        previous_tier=previous_tier,
        new_tier=new_tier,
        policy_id=policy_id,
        size_bytes=size_bytes,
        details=details,
    )
    session.add(record)
    await session.flush()

    logger.info(
        "tier_transition",
        resource=f"{resource_type}/{resource_id}",
        from_tier=previous_tier.value,
        to_tier=new_tier.value,
        size_bytes=size_bytes,
    )
    return record


async def get_tiering_summary(session: AsyncSession) -> dict[str, Any]:
    """Summary of data across tiers."""
    query = (
        select(
            TieringRecord.new_tier,
            func.count(TieringRecord.id).label("count"),
            func.sum(TieringRecord.size_bytes).label("total_bytes"),
        )
        .group_by(TieringRecord.new_tier)
    )

    result = await session.execute(query)
    tiers = {}
    for row in result.all():
        tiers[row.new_tier.value] = {
            "count": row.count,
            "total_bytes": row.total_bytes or 0,
            "total_mb": round((row.total_bytes or 0) / (1024 * 1024), 2),
        }

    return {"tiers": tiers}


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize_policy(policy: TieringPolicy) -> dict[str, Any]:
    return {
        "id": str(policy.id),
        "name": policy.name,
        "resource_type": policy.resource_type,
        "hot_to_warm_days": policy.hot_to_warm_days,
        "warm_to_cold_days": policy.warm_to_cold_days,
        "is_enabled": policy.is_enabled,
        "config": policy.config,
        "created_at": policy.created_at.isoformat() if policy.created_at else None,
    }
