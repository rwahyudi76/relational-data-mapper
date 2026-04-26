"""Error analytics, metrics, alerts, and SLO API routes.

    GET  /api/v1/analytics/errors           — top errors
    GET  /api/v1/analytics/errors/by-column — errors by column
    GET  /api/v1/analytics/errors/trend     — error trend over time
    GET  /api/v1/analytics/errors/rate      — error rate
    GET  /api/v1/analytics/errors/severity  — severity breakdown
    GET  /api/v1/analytics/transfer         — transfer stats
    GET  /api/v1/analytics/transfer/by-user — stats by user
    GET  /api/v1/analytics/transfer/daily   — daily trend
    GET  /api/v1/analytics/cost/estimate    — pre-execution cost estimate
    GET  /api/v1/analytics/cost/summary     — cloud cost summary
    GET  /api/v1/analytics/cost/trend       — cost trend

    CRUD /api/v1/alerts/rules               — alert rules
    GET  /api/v1/alerts/events              — alert events

    CRUD /api/v1/slo                        — SLO definitions
    GET  /api/v1/slo/measure                — measure all active SLOs

    GET  /metrics                           — Prometheus-compatible metrics
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from src.db.session import get_session
from src.services import alerts as alerts_svc
from src.services import analytics as analytics_svc
from src.services import cost_estimator, cost_tracker, slo_tracker
from src.services import metrics as metrics_svc
from src.services import transfer_stats as stats_svc

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["analytics"])


# ── Error analytics ──────────────────────────────────────────────────────────


@router.get("/analytics/errors")
async def get_top_errors(
    session: AsyncSession = Depends(get_session),
    limit: int = Query(10, ge=1, le=50),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    project_id: uuid.UUID | None = Query(None),
) -> list[dict]:
    return await analytics_svc.get_top_errors(
        session, limit=limit, from_date=from_date, to_date=to_date, project_id=project_id
    )


@router.get("/analytics/errors/by-column")
async def get_errors_by_column(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> list[dict]:
    return await analytics_svc.get_errors_by_column(
        session, from_date=from_date, to_date=to_date, limit=limit
    )


@router.get("/analytics/errors/trend")
async def get_error_trend(
    session: AsyncSession = Depends(get_session),
    interval: str = Query("hour", regex="^(hour|day)$"),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
) -> list[dict]:
    return await analytics_svc.get_error_trend(
        session, interval=interval, from_date=from_date, to_date=to_date
    )


@router.get("/analytics/errors/rate")
async def get_error_rate(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
) -> dict:
    return await analytics_svc.get_error_rate(session, from_date=from_date, to_date=to_date)


@router.get("/analytics/errors/severity")
async def get_severity_breakdown(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
) -> dict:
    return await analytics_svc.get_severity_breakdown(
        session, from_date=from_date, to_date=to_date
    )


# ── Transfer stats ───────────────────────────────────────────────────────────


@router.get("/analytics/transfer")
async def get_transfer_summary(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
) -> dict:
    return await stats_svc.get_transfer_summary(session, from_date=from_date, to_date=to_date)


@router.get("/analytics/transfer/by-user")
async def get_stats_by_user(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> list[dict]:
    return await stats_svc.get_stats_by_user(
        session, from_date=from_date, to_date=to_date, limit=limit
    )


@router.get("/analytics/transfer/by-project")
async def get_stats_by_project(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> list[dict]:
    return await stats_svc.get_stats_by_project(
        session, from_date=from_date, to_date=to_date, limit=limit
    )


@router.get("/analytics/transfer/daily")
async def get_daily_trend(
    session: AsyncSession = Depends(get_session),
    days: int = Query(30, ge=1, le=365),
) -> list[dict]:
    return await stats_svc.get_daily_trend(session, days=days)


# ── Cost estimation ──────────────────────────────────────────────────────────


class CostEstimateRequest(BaseModel):
    total_rows: int = Field(..., ge=1)
    columns_per_row: int = Field(10, ge=1, le=1000)
    has_ai_transforms: bool = False
    ai_tokens_per_row: int = Field(200, ge=0)
    target_tables: int = Field(1, ge=1, le=100)
    avg_row_size_bytes: int = Field(500, ge=1)
    batch_size: int = Field(1000, ge=1)


@router.post("/analytics/cost/estimate")
async def estimate_cost(request: CostEstimateRequest) -> dict:
    """Estimate cost before executing a job."""
    estimate = cost_estimator.estimate_job_cost(
        total_rows=request.total_rows,
        columns_per_row=request.columns_per_row,
        has_ai_transforms=request.has_ai_transforms,
        ai_tokens_per_row=request.ai_tokens_per_row,
        target_tables=request.target_tables,
        avg_row_size_bytes=request.avg_row_size_bytes,
        batch_size=request.batch_size,
    )
    return estimate.to_dict()


@router.get("/analytics/cost/summary")
async def get_cost_summary(
    session: AsyncSession = Depends(get_session),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    workspace_id: uuid.UUID | None = Query(None),
) -> dict:
    return await cost_tracker.get_cost_summary(
        session, from_date=from_date, to_date=to_date, workspace_id=workspace_id
    )


@router.get("/analytics/cost/trend")
async def get_cost_trend(
    session: AsyncSession = Depends(get_session),
    days: int = Query(30, ge=1, le=365),
    category: str | None = Query(None),
) -> list[dict]:
    cat = cost_tracker.CostCategory(category) if category else None
    return await cost_tracker.get_cost_trend(session, days=days, category=cat)


@router.get("/analytics/cost/budgets")
async def list_budget_alerts(
    session: AsyncSession = Depends(get_session),
    workspace_id: uuid.UUID | None = Query(None),
) -> list[dict]:
    return await cost_tracker.list_budget_alerts(session, workspace_id)


@router.get("/analytics/cost/budget-status")
async def check_budget_status(
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    return await cost_tracker.check_budget_alerts(session)


# ── Alert rules CRUD ─────────────────────────────────────────────────────────


class CreateAlertRuleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    condition: str
    threshold: float
    channel: str
    channel_config: dict
    severity: str = "warning"
    cooldown_minutes: int = Field(30, ge=1)
    workspace_id: uuid.UUID | None = None


class UpdateAlertRuleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    condition: str | None = None
    threshold: float | None = None
    channel: str | None = None
    channel_config: dict | None = None
    severity: str | None = None
    is_enabled: bool | None = None
    cooldown_minutes: int | None = None


@router.get("/alerts/rules")
async def list_alert_rules(
    session: AsyncSession = Depends(get_session),
    workspace_id: uuid.UUID | None = Query(None),
    is_enabled: bool | None = Query(None),
) -> list[dict]:
    return await alerts_svc.list_alert_rules(
        session, workspace_id=workspace_id, is_enabled=is_enabled
    )


@router.post("/alerts/rules", status_code=201)
async def create_alert_rule(
    request: CreateAlertRuleRequest,
    session: AsyncSession = Depends(get_session),
    # TODO: inject current_user from auth dependency
) -> dict:
    rule = await alerts_svc.create_alert_rule(
        session,
        name=request.name,
        description=request.description,
        condition=alerts_svc.AlertCondition(request.condition),
        threshold=request.threshold,
        channel=alerts_svc.AlertChannel(request.channel),
        channel_config=request.channel_config,
        created_by=uuid.uuid4(),  # TODO: replace with actual user ID
        workspace_id=request.workspace_id,
        severity=alerts_svc.AlertSeverity(request.severity),
        cooldown_minutes=request.cooldown_minutes,
    )
    return alerts_svc._serialize_rule(rule)


@router.get("/alerts/rules/{rule_id}")
async def get_alert_rule(
    rule_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    rule = await alerts_svc.get_alert_rule(session, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    return alerts_svc._serialize_rule(rule)


@router.patch("/alerts/rules/{rule_id}")
async def update_alert_rule(
    rule_id: uuid.UUID,
    request: UpdateAlertRuleRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    updates = {k: v for k, v in request.model_dump().items() if v is not None}
    if "condition" in updates:
        updates["condition"] = alerts_svc.AlertCondition(updates["condition"])
    if "channel" in updates:
        updates["channel"] = alerts_svc.AlertChannel(updates["channel"])
    if "severity" in updates:
        updates["severity"] = alerts_svc.AlertSeverity(updates["severity"])

    rule = await alerts_svc.update_alert_rule(session, rule_id, **updates)
    if not rule:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    return alerts_svc._serialize_rule(rule)


@router.delete("/alerts/rules/{rule_id}", status_code=204)
async def delete_alert_rule(
    rule_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> None:
    deleted = await alerts_svc.delete_alert_rule(session, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Alert rule not found")


@router.get("/alerts/events")
async def list_alert_events(
    session: AsyncSession = Depends(get_session),
    rule_id: uuid.UUID | None = Query(None),
    acknowledged: bool | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict:
    return await alerts_svc.list_alert_events(
        session, rule_id=rule_id, acknowledged=acknowledged, page=page, page_size=page_size
    )


@router.post("/alerts/events/{event_id}/acknowledge")
async def acknowledge_alert(
    event_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    event = await alerts_svc.acknowledge_alert(
        session, event_id, acknowledged_by=uuid.uuid4()  # TODO: inject user
    )
    if not event:
        raise HTTPException(status_code=404, detail="Alert event not found")
    return alerts_svc._serialize_event(event)


# ── SLO endpoints ────────────────────────────────────────────────────────────


class CreateSLORequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    metric: str
    target_value: float
    window: str
    workspace_id: uuid.UUID | None = None
    config: dict | None = None


@router.get("/slo")
async def list_slos(
    session: AsyncSession = Depends(get_session),
    workspace_id: uuid.UUID | None = Query(None),
    is_active: bool | None = Query(True),
) -> list[dict]:
    return await slo_tracker.list_slos(session, workspace_id=workspace_id, is_active=is_active)


@router.post("/slo", status_code=201)
async def create_slo(
    request: CreateSLORequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    slo = await slo_tracker.create_slo(
        session,
        name=request.name,
        description=request.description,
        metric=slo_tracker.SLOMetric(request.metric),
        target_value=request.target_value,
        window=slo_tracker.SLOWindow(request.window),
        workspace_id=request.workspace_id,
        config=request.config,
    )
    return slo_tracker._serialize_slo(slo)


@router.get("/slo/measure")
async def measure_all_slos(
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Measure all active SLOs and return current status."""
    return await slo_tracker.measure_all_slos(session)


@router.get("/slo/{slo_id}")
async def get_slo(
    slo_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    slo = await slo_tracker.get_slo(session, slo_id)
    if not slo:
        raise HTTPException(status_code=404, detail="SLO not found")
    return slo_tracker._serialize_slo(slo)


@router.delete("/slo/{slo_id}", status_code=204)
async def delete_slo(
    slo_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> None:
    if not await slo_tracker.delete_slo(session, slo_id):
        raise HTTPException(status_code=404, detail="SLO not found")


# ── Prometheus metrics ───────────────────────────────────────────────────────


@router.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
async def prometheus_metrics() -> str:
    """Prometheus-compatible /metrics endpoint."""
    return metrics_svc.export_prometheus_metrics()
