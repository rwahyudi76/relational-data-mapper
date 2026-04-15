"""Admin API routes — system health, recovery, memory profiling, storage tiering.

    GET  /api/v1/admin/health           — system health dashboard
    POST /api/v1/admin/recovery/sweep   — run full recovery sweep
    POST /api/v1/admin/recovery/stuck-jobs — recover stuck jobs
    POST /api/v1/admin/recovery/stale-locks — clear stale locks
    GET  /api/v1/admin/memory           — memory profiler snapshot
    POST /api/v1/admin/memory/start     — start memory profiling
    POST /api/v1/admin/memory/stop      — stop memory profiling
    GET  /api/v1/admin/storage/tiers    — storage tier summary
    POST /api/v1/admin/storage/policies — create tiering policy
    GET  /api/v1/admin/storage/policies — list tiering policies
    GET  /api/v1/admin/captured-requests — list captured failed requests
    GET  /api/v1/admin/job-metrics/{job_id} — per-job metrics
    GET  /api/v1/admin/metrics/summary  — aggregate metrics summary
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.session import get_session
from src.services import system_health
from src.services import recovery
from src.services import memory_profiler
from src.services import storage_tiering
from src.services import request_capture
from src.services import metrics as metrics_svc
from src.services import error_classifier

router = APIRouter(prefix="/admin", tags=["admin"])


# ── System health ────────────────────────────────────────────────────────────


@router.get("/health")
async def get_system_health_dashboard(
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Comprehensive system health: DB, Redis, workers, jobs, system resources."""
    return await system_health.get_system_health(session)


# ── Self-healing / recovery ──────────────────────────────────────────────────


@router.post("/recovery/sweep")
async def run_recovery_sweep(
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Execute all recovery actions: stuck jobs, stale locks, worker health."""
    return await recovery.run_recovery_sweep(session)


@router.post("/recovery/stuck-jobs")
async def recover_stuck_jobs(
    timeout_minutes: int = Query(30, ge=5, le=1440),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Recover jobs stuck in RUNNING state."""
    return await recovery.recover_stuck_jobs(session, timeout_minutes=timeout_minutes)


@router.post("/recovery/stale-locks")
async def clear_stale_locks(
    timeout_minutes: int = Query(15, ge=1, le=120),
) -> list[dict]:
    """Clear stale Redis locks."""
    return await recovery.clear_stale_locks(timeout_minutes=timeout_minutes)


@router.post("/recovery/orphaned-jobs")
async def recover_orphaned_jobs(
    timeout_minutes: int = Query(60, ge=10, le=1440),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Recover jobs stuck in QUEUED state."""
    return await recovery.recover_orphaned_queued_jobs(session, timeout_minutes=timeout_minutes)


@router.get("/recovery/worker-health")
async def check_worker_health() -> dict:
    """Check Celery worker health status."""
    return await recovery.check_worker_health()


# ── Memory profiling ─────────────────────────────────────────────────────────


@router.get("/memory")
async def get_memory_snapshot(
    threshold_mb: float = Query(512, ge=32, le=8192),
    top_n: int = Query(20, ge=1, le=100),
) -> dict:
    """Take a memory usage snapshot."""
    snapshot = memory_profiler.take_snapshot(threshold_mb=threshold_mb, top_n=top_n)
    return snapshot.to_dict()


@router.post("/memory/start")
async def start_memory_profiling() -> dict:
    """Start tracemalloc memory profiling."""
    started = memory_profiler.start_profiling()
    return {
        "started": started,
        "is_profiling": memory_profiler.is_profiling(),
    }


@router.post("/memory/stop")
async def stop_memory_profiling() -> dict:
    """Stop tracemalloc memory profiling."""
    stopped = memory_profiler.stop_profiling()
    return {
        "stopped": stopped,
        "is_profiling": memory_profiler.is_profiling(),
    }


@router.get("/memory/gc")
async def get_gc_stats() -> dict:
    """Get garbage collector statistics."""
    return memory_profiler.get_gc_stats()


# ── Storage tiering ──────────────────────────────────────────────────────────


class CreateTieringPolicyRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    resource_type: str = Field(..., min_length=1, max_length=100)
    hot_to_warm_days: int = Field(30, ge=1)
    warm_to_cold_days: int = Field(90, ge=1)
    workspace_id: uuid.UUID | None = None
    config: dict | None = None


@router.get("/storage/tiers")
async def get_tiering_summary(
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Summary of data across hot/warm/cold storage tiers."""
    return await storage_tiering.get_tiering_summary(session)


@router.get("/storage/policies")
async def list_tiering_policies(
    session: AsyncSession = Depends(get_session),
    workspace_id: uuid.UUID | None = Query(None),
) -> list[dict]:
    return await storage_tiering.list_policies(session, workspace_id)


@router.post("/storage/policies", status_code=201)
async def create_tiering_policy(
    request: CreateTieringPolicyRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    policy = await storage_tiering.create_policy(
        session,
        name=request.name,
        resource_type=request.resource_type,
        hot_to_warm_days=request.hot_to_warm_days,
        warm_to_cold_days=request.warm_to_cold_days,
        workspace_id=request.workspace_id,
        config=request.config,
    )
    return storage_tiering._serialize_policy(policy)


@router.patch("/storage/policies/{policy_id}")
async def update_tiering_policy(
    policy_id: uuid.UUID,
    request: dict,
    session: AsyncSession = Depends(get_session),
) -> dict:
    policy = await storage_tiering.update_policy(session, policy_id, **request)
    if not policy:
        raise HTTPException(status_code=404, detail="Tiering policy not found")
    return storage_tiering._serialize_policy(policy)


@router.delete("/storage/policies/{policy_id}", status_code=204)
async def delete_tiering_policy(
    policy_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> None:
    if not await storage_tiering.delete_policy(session, policy_id):
        raise HTTPException(status_code=404, detail="Tiering policy not found")


# ── Captured requests ────────────────────────────────────────────────────────


@router.get("/captured-requests")
async def list_captured_requests(
    session: AsyncSession = Depends(get_session),
    status_code: int | None = Query(None),
    method: str | None = Query(None),
    path_contains: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict:
    return await request_capture.list_captured_requests(
        session,
        status_code=status_code,
        method=method,
        path_contains=path_contains,
        page=page,
        page_size=page_size,
    )


@router.get("/captured-requests/{capture_id}")
async def get_captured_request(
    capture_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    record = await request_capture.get_captured_request(session, capture_id)
    if not record:
        raise HTTPException(status_code=404, detail="Captured request not found")
    return request_capture._serialize(record)


@router.post("/captured-requests/cleanup")
async def cleanup_expired_captures(
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Delete expired captured requests (past 7-day retention)."""
    count = await request_capture.cleanup_expired(session)
    return {"deleted": count}


# ── Job metrics ──────────────────────────────────────────────────────────────


@router.get("/job-metrics/{job_id}")
async def get_job_metrics(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    m = await metrics_svc.get_job_metrics(session, job_id)
    if not m:
        raise HTTPException(status_code=404, detail="Metrics not found for this job")
    return {
        "job_id": str(m.job_id),
        "total_duration_ms": m.total_duration_ms,
        "rows_per_second": m.rows_per_second,
        "total_rows_processed": m.total_rows_processed,
        "avg_batch_time_ms": m.avg_batch_time_ms,
        "read_time_ms": m.read_time_ms,
        "transform_time_ms": m.transform_time_ms,
        "db_write_time_ms": m.db_write_time_ms,
        "validation_time_ms": m.validation_time_ms,
        "batch_count": m.batch_count,
        "error_count": m.error_count,
        "retry_count": m.retry_count,
        "details": m.details,
    }


@router.get("/metrics/summary")
async def get_metrics_summary(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
) -> dict:
    return await metrics_svc.get_metrics_summary(session, from_date=from_date, to_date=to_date)


# ── Error classification ─────────────────────────────────────────────────────


class ClassifyErrorRequest(BaseModel):
    error_message: str
    error_code: str = "UNKNOWN"
    context: dict | None = None


@router.post("/classify-error")
async def classify_error(request: ClassifyErrorRequest) -> dict:
    """Classify an error message into transient/permanent/user-error."""
    result = error_classifier.classify_error(
        request.error_message,
        error_code=request.error_code,
        context=request.context,
    )
    return result.to_dict()
