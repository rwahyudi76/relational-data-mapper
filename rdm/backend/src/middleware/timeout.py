"""Request timeout middleware."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from src.config import get_settings
from src.errors.base import RequestTimeoutError

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger(__name__)


class TimeoutMiddleware(BaseHTTPMiddleware):
    """Enforce a maximum request processing time (default 30s)."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        timeout = settings.REQUEST_TIMEOUT_SECONDS

        # Long-running endpoints get extended timeout
        if request.url.path.startswith("/api/v1/jobs") and request.method == "POST":
            timeout = 120  # Job creation can be slow
        elif request.url.path.startswith("/api/v1/connections/test"):
            timeout = 60  # Connection testing needs time

        try:
            return await asyncio.wait_for(call_next(request), timeout=timeout)
        except TimeoutError as err:
            logger.error(
                "request_timeout",
                path=request.url.path,
                method=request.method,
                timeout=timeout,
            )
            raise RequestTimeoutError(
                f"Request timed out after {timeout}s",
                detail={"timeout_seconds": timeout},
            ) from err
