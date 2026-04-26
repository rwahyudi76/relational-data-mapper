"""RDM Backend — FastAPI application entry point.

Run with:
    uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import structlog
from fastapi import FastAPI
from fastapi.responses import ORJSONResponse

from src.cache.redis import close_redis, init_redis
from src.config import get_settings
from src.reqtrace import ReqTraceMiddleware
from src.db.session import async_engine
from src.errors import register_error_handlers
from src.middleware import setup_middleware
from src.middleware.logging import configure_structlog
from src.routes import api_v1_router
from src.routes.health import router as health_router
from src.ws.routes import router as ws_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan — startup and shutdown hooks."""
    settings = get_settings()

    # ── Startup ──────────────────────────────────────────────────────
    configure_structlog()
    logger.info(
        "app_starting",
        app=settings.APP_NAME,
        env=settings.APP_ENV,
        debug=settings.DEBUG,
    )

    # Initialize Redis
    try:
        await init_redis()
    except Exception as exc:
        logger.error("redis_init_failed", error=str(exc))
        # Don't block startup — Redis is degraded but not fatal

    logger.info("app_started")

    yield

    # ── Shutdown ─────────────────────────────────────────────────────
    logger.info("app_shutting_down")

    # Close Redis
    await close_redis()

    # Dispose SQLAlchemy engine (closes connection pool)
    await async_engine.dispose()

    logger.info("app_stopped")


def create_app() -> FastAPI:
    """Factory function for the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="RDM — Relational Data Mapper",
        description=(
            "Visual database migration platform. "
            "Map schemas, transform data, execute migrations with real-time progress."
        ),
        version="0.1.0",
        docs_url="/docs" if settings.is_development else None,
        redoc_url="/redoc" if settings.is_development else None,
        openapi_url="/openapi.json" if settings.is_development else None,
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )

    # reqtrace: per-request tracing + N+1 detection
    app.add_middleware(ReqTraceMiddleware)

    # Register error handlers
    register_error_handlers(app)

    # Register middleware
    setup_middleware(app)

    # Mount routers
    app.include_router(health_router)  # /health, /ready, /version (no prefix)
    app.include_router(api_v1_router)  # /api/v1/...
    app.include_router(ws_router)      # /ws/...

    return app


app = create_app()
