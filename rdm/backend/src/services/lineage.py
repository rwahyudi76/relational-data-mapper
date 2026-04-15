"""Data lineage tracking — source-to-target row-level provenance.

Records every data flow: which source row was transformed into which target
row, by which job, and with what transformations applied.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, UUIDMixin, TimestampMixin

logger = structlog.get_logger(__name__)


# ── Model ────────────────────────────────────────────────────────────────────


class LineageRecord(UUIDMixin, TimestampMixin, Base):
    """Row-level data lineage record."""

    __tablename__ = "lineage_records"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, index=True
    )
    source_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connections.id"), nullable=True
    )
    source_table: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_row_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    target_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connections.id"), nullable=True
    )
    target_table: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    target_row_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    target_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    transforms_applied: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="success", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<LineageRecord {self.source_table}.{self.source_row_id} "
            f"-> {self.target_table}.{self.target_row_id}>"
        )


# ── Service functions ────────────────────────────────────────────────────────


async def record_lineage(
    session: AsyncSession,
    *,
    job_id: uuid.UUID,
    source_table: str,
    source_row_id: str,
    target_table: str,
    target_row_id: str | None = None,
    source_connection_id: uuid.UUID | None = None,
    target_connection_id: uuid.UUID | None = None,
    source_data: dict[str, Any] | None = None,
    target_data: dict[str, Any] | None = None,
    transforms_applied: dict[str, Any] | None = None,
    status: str = "success",
    error_message: str | None = None,
) -> LineageRecord:
    """Create a lineage record for a single row transformation."""
    record = LineageRecord(
        job_id=job_id,
        source_connection_id=source_connection_id,
        source_table=source_table,
        source_row_id=source_row_id,
        source_data=source_data,
        target_connection_id=target_connection_id,
        target_table=target_table,
        target_row_id=target_row_id,
        target_data=target_data,
        transforms_applied=transforms_applied,
        status=status,
        error_message=error_message,
    )
    session.add(record)
    await session.flush()
    return record


async def record_lineage_batch(
    session: AsyncSession,
    records: list[dict[str, Any]],
) -> int:
    """Bulk-insert lineage records for performance. Returns count inserted."""
    if not records:
        return 0

    objects = [LineageRecord(**r) for r in records]
    session.add_all(objects)
    await session.flush()
    logger.info("lineage_batch_recorded", count=len(objects))
    return len(objects)


async def get_row_lineage(
    session: AsyncSession,
    table: str,
    row_id: str,
    *,
    direction: str = "both",
) -> dict[str, Any]:
    """Get lineage for a specific row — upstream (source), downstream (target), or both."""
    result: dict[str, Any] = {"table": table, "row_id": row_id}

    if direction in ("both", "upstream"):
        query = (
            select(LineageRecord)
            .where(LineageRecord.target_table == table, LineageRecord.target_row_id == row_id)
            .order_by(LineageRecord.created_at.desc())
        )
        rows = await session.execute(query)
        result["upstream"] = [_serialize(r) for r in rows.scalars().all()]

    if direction in ("both", "downstream"):
        query = (
            select(LineageRecord)
            .where(LineageRecord.source_table == table, LineageRecord.source_row_id == row_id)
            .order_by(LineageRecord.created_at.desc())
        )
        rows = await session.execute(query)
        result["downstream"] = [_serialize(r) for r in rows.scalars().all()]

    return result


async def get_job_lineage(
    session: AsyncSession,
    job_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """Get all lineage records for a specific job, paginated."""
    base = select(LineageRecord).where(LineageRecord.job_id == job_id)

    count_q = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_q)).scalar() or 0

    offset = (page - 1) * page_size
    query = base.order_by(LineageRecord.created_at.asc()).offset(offset).limit(page_size)
    rows = await session.execute(query)

    return {
        "job_id": str(job_id),
        "items": [_serialize(r) for r in rows.scalars().all()],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def get_lineage_graph(
    session: AsyncSession,
    job_id: uuid.UUID,
) -> dict[str, Any]:
    """Build a simplified lineage graph: source_tables -> target_tables with counts."""
    query = (
        select(
            LineageRecord.source_table,
            LineageRecord.target_table,
            func.count().label("row_count"),
        )
        .where(LineageRecord.job_id == job_id)
        .group_by(LineageRecord.source_table, LineageRecord.target_table)
    )
    result = await session.execute(query)
    edges = [
        {"source": row.source_table, "target": row.target_table, "rows": row.row_count}
        for row in result.all()
    ]
    return {"job_id": str(job_id), "edges": edges}


# ── Serialization ────────────────────────────────────────────────────────────


def _serialize(record: LineageRecord) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "job_id": str(record.job_id),
        "source_table": record.source_table,
        "source_row_id": record.source_row_id,
        "source_data": record.source_data,
        "target_table": record.target_table,
        "target_row_id": record.target_row_id,
        "target_data": record.target_data,
        "transforms_applied": record.transforms_applied,
        "status": record.status,
        "error_message": record.error_message,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }
