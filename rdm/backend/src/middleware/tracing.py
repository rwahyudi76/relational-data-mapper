"""OpenTelemetry tracing middleware — request-level span creation.

Creates a root span for each incoming HTTP request with standard
attributes (method, path, status_code, user_id).

Works gracefully when the OpenTelemetry SDK is not installed —
falls back to no-op spans.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from src.middleware.correlation import get_correlation_id
from src.services.otel import get_tracer

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger(__name__)


class TracingMiddleware(BaseHTTPMiddleware):
    """Create an OTel span for each HTTP request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        tracer = get_tracer()
        span_name = f"{request.method} {request.url.path}"

        with tracer.start_as_current_span(span_name) as span:
            # Set standard HTTP attributes
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.url", str(request.url))
            span.set_attribute("http.scheme", request.url.scheme)
            span.set_attribute("http.target", request.url.path)
            span.set_attribute("http.host", request.url.hostname or "unknown")

            # Correlation ID
            correlation_id = get_correlation_id()
            if correlation_id:
                span.set_attribute("rdm.correlation_id", correlation_id)

            # User ID if available
            user_id = getattr(request.state, "user_id", None)
            if user_id:
                span.set_attribute("rdm.user_id", str(user_id))

            # Client IP
            if request.client:
                span.set_attribute("http.client_ip", request.client.host)

            start = time.perf_counter()

            try:
                response = await call_next(request)
                duration_ms = (time.perf_counter() - start) * 1000

                span.set_attribute("http.status_code", response.status_code)
                span.set_attribute("rdm.duration_ms", round(duration_ms, 2))

                if response.status_code >= 400:
                    span.set_attribute("error", True)

                return response

            except Exception as exc:
                duration_ms = (time.perf_counter() - start) * 1000
                span.set_attribute("error", True)
                span.set_attribute("error.type", type(exc).__name__)
                span.set_attribute("error.message", str(exc)[:500])
                span.set_attribute("rdm.duration_ms", round(duration_ms, 2))
                raise
