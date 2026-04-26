"""N+1 query detection middleware (development mode only).

Tracks the number of SQL queries executed per request.
If the count exceeds a threshold, logs a warning.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger(__name__)

# Per-request query counter
_query_count: ContextVar[int] = ContextVar("query_count", default=0)
_query_log: ContextVar[list[str]] = ContextVar("query_log")

# Thresholds
WARN_THRESHOLD = 10
CRITICAL_THRESHOLD = 25


def on_query_executed(statement: str) -> None:
    """Called by SQLAlchemy event listener when a query is executed."""
    count = _query_count.get(0)
    _query_count.set(count + 1)
    queries = _query_log.get([])
    queries.append(statement[:200])  # Truncate for safety
    _query_log.set(queries)


class NPlus1DetectionMiddleware(BaseHTTPMiddleware):
    """Detect N+1 query patterns during development."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Reset counters
        _query_count.set(0)
        _query_log.set([])

        response = await call_next(request)

        count = _query_count.get(0)
        if count >= CRITICAL_THRESHOLD:
            logger.error(
                "n_plus_1_critical",
                path=request.url.path,
                method=request.method,
                query_count=count,
                queries=_query_log.get([])[:10],  # Log first 10
            )
        elif count >= WARN_THRESHOLD:
            logger.warning(
                "n_plus_1_warning",
                path=request.url.path,
                method=request.method,
                query_count=count,
            )

        # Add header in dev mode
        response.headers["X-Query-Count"] = str(count)
        return response
