"""Audit logging service — immutable, append-only action log.

Every state-changing operation is recorded with user context, IP,
and before/after snapshots. Entries are never updated or deleted.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import func, select

from src.models.audit import AuditLog

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ── Core write operations ────────────────────────────────────────────────────


async def create_audit_entry(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    old_values: dict[str, Any] | None = None,
    new_values: dict[str, Any] | None = None,
    metadata_extra: dict[str, Any] | None = None,
    workspace_id: uuid.UUID | None = None,
) -> AuditLog:
    """Append an immutable audit log entry."""
    entry = AuditLog(
        user_id=user_id,
        workspace_id=workspace_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        user_agent=user_agent,
        old_values=old_values,
        new_values=new_values,
        metadata_extra=metadata_extra,
    )
    session.add(entry)
    await session.flush()

    logger.info(
        "audit_entry_created",
        audit_id=str(entry.id),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        user_id=str(user_id) if user_id else None,
    )
    return entry


# ── Query operations ─────────────────────────────────────────────────────────


async def list_audit_logs(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    workspace_id: uuid.UUID | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Return paginated, filterable audit log entries (newest first)."""
    query = select(AuditLog)

    if user_id:
        query = query.where(AuditLog.user_id == user_id)
    if action:
        query = query.where(AuditLog.action == action)
    if resource_type:
        query = query.where(AuditLog.resource_type == resource_type)
    if resource_id:
        query = query.where(AuditLog.resource_id == resource_id)
    if workspace_id:
        query = query.where(AuditLog.workspace_id == workspace_id)
    if from_date:
        query = query.where(AuditLog.created_at >= from_date)
    if to_date:
        query = query.where(AuditLog.created_at <= to_date)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await session.execute(count_query)).scalar() or 0

    # Paginate
    offset = (page - 1) * page_size
    query = query.order_by(AuditLog.created_at.desc()).offset(offset).limit(page_size)
    result = await session.execute(query)
    entries = result.scalars().all()

    return {
        "items": [_serialize_entry(e) for e in entries],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
    }


async def get_audit_entry(
    session: AsyncSession,
    audit_id: uuid.UUID,
) -> AuditLog | None:
    """Fetch a single audit log entry by ID."""
    result = await session.execute(select(AuditLog).where(AuditLog.id == audit_id))
    return result.scalar_one_or_none()


async def get_resource_history(
    session: AsyncSession,
    resource_type: str,
    resource_id: str,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return the full change history for a specific resource."""
    query = (
        select(AuditLog)
        .where(AuditLog.resource_type == resource_type, AuditLog.resource_id == resource_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(query)
    return [_serialize_entry(e) for e in result.scalars().all()]


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize_entry(entry: AuditLog) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "user_id": str(entry.user_id) if entry.user_id else None,
        "workspace_id": str(entry.workspace_id) if entry.workspace_id else None,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "ip_address": entry.ip_address,
        "user_agent": entry.user_agent,
        "old_values": entry.old_values,
        "new_values": entry.new_values,
        "metadata_extra": entry.metadata_extra,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }
