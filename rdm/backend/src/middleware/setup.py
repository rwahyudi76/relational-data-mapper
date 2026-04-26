"""Register all middleware on the FastAPI app.

Middleware execute in reverse registration order (last registered = outermost).
Order matters: correlation ID must be outermost so every layer can use it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.middleware.gzip import GZipMiddleware

from src.config import get_settings
from src.middleware.audit_log import AuditLogMiddleware
from src.middleware.correlation import CorrelationIdMiddleware
from src.middleware.cors import setup_cors
from src.middleware.idempotency import IdempotencyMiddleware
from src.middleware.jwt import JWTAuthMiddleware
from src.middleware.logging import StructuredLoggingMiddleware
from src.middleware.n_plus_one import NPlus1DetectionMiddleware
from src.middleware.rate_limit import RateLimitMiddleware
from src.middleware.request_size import RequestSizeLimitMiddleware
from src.middleware.sanitization import InputSanitizationMiddleware
from src.middleware.security_headers import SecurityHeadersMiddleware
from src.middleware.timeout import TimeoutMiddleware
from src.middleware.tracing import TracingMiddleware

if TYPE_CHECKING:
    from fastapi import FastAPI


def setup_middleware(app: FastAPI) -> None:
    """Attach all middleware in the correct order.

    Execution order (outermost first):
        1. CorrelationId — assigns request ID
        2. Tracing — OpenTelemetry request spans
        3. StructuredLogging — logs request/response
        4. SecurityHeaders — adds security headers
        5. GZip — compresses responses
        6. RequestSizeLimit — rejects oversized bodies
        7. Timeout — enforces request timeout
        8. RateLimit — throttles per user
        9. AuditLog — log state-changing requests
       10. Idempotency — dedup writes
       11. InputSanitization — clean inputs
       12. N+1 Detection — dev mode only
       13. CORS — handle preflight
    """
    settings = get_settings()

    # CORS (must be first added = innermost, so preflight is handled)
    setup_cors(app)

    # N+1 detection (dev only)
    if settings.is_development:
        app.add_middleware(NPlus1DetectionMiddleware)

    # Input sanitization
    app.add_middleware(InputSanitizationMiddleware)

    # Idempotency keys
    app.add_middleware(IdempotencyMiddleware)

    # JWT authentication (validates tokens, injects user context)
    app.add_middleware(JWTAuthMiddleware)

    # Audit logging (auto-log state-changing requests)
    app.add_middleware(AuditLogMiddleware)

    # Rate limiting
    app.add_middleware(RateLimitMiddleware)

    # Request timeout
    app.add_middleware(TimeoutMiddleware)

    # Request size limit
    app.add_middleware(RequestSizeLimitMiddleware)

    # Compression
    app.add_middleware(GZipMiddleware, minimum_size=500)

    # Security headers
    app.add_middleware(SecurityHeadersMiddleware)

    # Structured logging
    app.add_middleware(StructuredLoggingMiddleware)

    # OpenTelemetry tracing
    app.add_middleware(TracingMiddleware)

    # Correlation ID (outermost)
    app.add_middleware(CorrelationIdMiddleware)
