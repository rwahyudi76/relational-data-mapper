"""Health check endpoints.

    GET /health  — liveness (is the process running?)
    GET /ready   — readiness (are dependencies available?)
    GET /version — app version and build info
"""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import APIRouter
from fastapi.responses import ORJSONResponse

from src.cache.redis import redis_health_check
from src.config import get_settings
from src.db.session import async_engine

router = APIRouter(tags=["health"])
logger = structlog.get_logger(__name__)


@router.get("/health", response_class=ORJSONResponse)
async def health_check() -> dict[str, str]:
    """Liveness probe — returns 200 if the process is running."""
    return {"status": "ok"}


@router.get("/ready", response_class=ORJSONResponse)
async def readiness_check() -> ORJSONResponse:
    """Readiness probe — checks database and Redis connectivity."""
    checks: dict[str, Any] = {}
    all_healthy = True

    # Check PostgreSQL
    try:
        async with async_engine.connect() as conn:
            await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        checks["database"] = {"status": "connected", "healthy": True}
    except Exception as exc:
        checks["database"] = {"status": "error", "healthy": False, "error": str(exc)}
        all_healthy = False

    # Check Redis
    redis_status = await redis_health_check()
    checks["redis"] = redis_status
    if not redis_status.get("healthy"):
        all_healthy = False

    status_code = 200 if all_healthy else 503
    return ORJSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if all_healthy else "degraded",
            "checks": checks,
        },
    )


@router.get("/version", response_class=ORJSONResponse)
async def version_info() -> dict[str, str]:
    """Return application version and environment info."""
    settings = get_settings()
    return {
        "app": settings.APP_NAME,
        "version": "0.1.0",
        "environment": settings.APP_ENV,
        "api_version": "v1",
    }
