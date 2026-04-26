"""Correlation ID middleware — assigns a unique ID to every request."""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from typing import TYPE_CHECKING

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

# Context var accessible from anywhere in the async call chain
correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Inject X-Request-ID into request state and response headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Use client-supplied ID or generate one
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        correlation_id_ctx.set(request_id)
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


def get_correlation_id() -> str:
    """Retrieve the current correlation ID."""
    return correlation_id_ctx.get()
