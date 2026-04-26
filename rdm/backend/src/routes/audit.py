"""Audit log and data lineage API routes.

    GET  /api/v1/audit              — paginated, filterable audit log
    GET  /api/v1/audit/{id}         — single audit entry
    GET  /api/v1/audit/resource/{type}/{id} — resource history
    GET  /api/v1/lineage/{table}/{row_id}   — data lineage for a row
    GET  /api/v1/lineage/job/{job_id}       — all lineage for a job
    GET  /api/v1/lineage/graph/{job_id}     — lineage graph for a job
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, Query

from src.db.session import get_session
from src.services import audit as audit_svc
from src.services import lineage as lineage_svc

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["audit"])


# ── Audit endpoints ─────────────────────────────────────────────────────────


@router.get("/audit")
async def list_audit_logs(
    session: AsyncSession = Depends(get_session),
    user_id: uuid.UUID | None = Query(None),
    action: str | None = Query(None),
    resource_type: str | None = Query(None),
    resource_id: str | None = Query(None),
    workspace_id: uuid.UUID | None = Query(None),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict:
    """Return paginated audit log entries with optional filters."""
    return await audit_svc.list_audit_logs(
        session,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        workspace_id=workspace_id,
        from_date=from_date,
        to_date=to_date,
        page=page,
        page_size=page_size,
    )


@router.get("/audit/{audit_id}")
async def get_audit_entry(
    audit_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Fetch a single audit log entry."""
    from fastapi import HTTPException

    entry = await audit_svc.get_audit_entry(session, audit_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Audit entry not found")
    return audit_svc._serialize_entry(entry)


@router.get("/audit/resource/{resource_type}/{resource_id}")
async def get_resource_history(
    resource_type: str,
    resource_id: str,
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Return the full change history for a specific resource."""
    return await audit_svc.get_resource_history(
        session, resource_type, resource_id, limit=limit
    )


# ── Lineage endpoints ───────────────────────────────────────────────────────


@router.get("/lineage/{table}/{row_id}")
async def get_row_lineage(
    table: str,
    row_id: str,
    direction: str = Query("both", regex="^(both|upstream|downstream)$"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Get upstream and/or downstream lineage for a specific row."""
    return await lineage_svc.get_row_lineage(
        session, table, row_id, direction=direction
    )


@router.get("/lineage/job/{job_id}")
async def get_job_lineage(
    job_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Get all lineage records for a job, paginated."""
    return await lineage_svc.get_job_lineage(
        session, job_id, page=page, page_size=page_size
    )


@router.get("/lineage/graph/{job_id}")
async def get_lineage_graph(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Get a simplified lineage graph: source -> target with row counts."""
    return await lineage_svc.get_lineage_graph(session, job_id)
