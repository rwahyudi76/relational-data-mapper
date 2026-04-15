"""Base exception classes with structured error codes.

Every RDM exception carries:
    - code:    Machine-readable code like 'RDM-1001'
    - message: Human-readable description
    - status:  HTTP status code
    - detail:  Optional dict of extra context (never includes secrets)
"""

from __future__ import annotations

from typing import Any


class RDMError(Exception):
    """Base exception for all RDM errors."""

    code: str = "RDM-0000"
    message: str = "An unexpected error occurred"
    status: int = 500

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status: int | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        if message:
            self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        self.detail = detail or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to API response format."""
        response: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.message,
            }
        }
        if self.detail:
            response["error"]["detail"] = self.detail
        return response


# ── RDM-1xxx: Authentication & Authorization ─────────────────────────────


class AuthenticationError(RDMError):
    code = "RDM-1001"
    message = "Authentication required"
    status = 401


class AuthorizationError(RDMError):
    code = "RDM-1002"
    message = "Insufficient permissions"
    status = 403


class TokenExpiredError(RDMError):
    code = "RDM-1003"
    message = "Token has expired"
    status = 401


class InvalidTokenError(RDMError):
    code = "RDM-1004"
    message = "Invalid token"
    status = 401


# ── RDM-2xxx: Data Source & Connection ────────────────────────────────────


class ConnectionError(RDMError):
    code = "RDM-2001"
    message = "Failed to connect to data source"
    status = 502


class ConnectionTestError(RDMError):
    code = "RDM-2002"
    message = "Connection test failed"
    status = 422


class SchemaIntrospectionError(RDMError):
    code = "RDM-2003"
    message = "Failed to introspect database schema"
    status = 502


# ── RDM-3xxx: Mapping & Transformation ───────────────────────────────────


class MappingError(RDMError):
    code = "RDM-3001"
    message = "Mapping configuration error"
    status = 422


class TransformationError(RDMError):
    code = "RDM-3002"
    message = "Transformation rule failed"
    status = 422


class MappingConflictError(RDMError):
    code = "RDM-3003"
    message = "Mapping version conflict"
    status = 409


# ── RDM-4xxx: Job Execution ──────────────────────────────────────────────


class JobExecutionError(RDMError):
    code = "RDM-4001"
    message = "Job execution failed"
    status = 500


class JobNotFoundError(RDMError):
    code = "RDM-4002"
    message = "Job not found"
    status = 404


class JobCancellationError(RDMError):
    code = "RDM-4003"
    message = "Failed to cancel job"
    status = 409


# ── RDM-5xxx: Validation ─────────────────────────────────────────────────


class ValidationError(RDMError):
    code = "RDM-5001"
    message = "Validation failed"
    status = 422


class NotFoundError(RDMError):
    code = "RDM-5002"
    message = "Resource not found"
    status = 404


class ConflictError(RDMError):
    code = "RDM-5003"
    message = "Resource conflict"
    status = 409


# ── RDM-6xxx: Rate Limiting ──────────────────────────────────────────────


class RateLimitError(RDMError):
    code = "RDM-6001"
    message = "Rate limit exceeded"
    status = 429


class IdempotencyConflictError(RDMError):
    code = "RDM-6002"
    message = "Duplicate request with same idempotency key"
    status = 409


# ── RDM-7xxx: External Services ──────────────────────────────────────────


class ExternalServiceError(RDMError):
    code = "RDM-7001"
    message = "External service error"
    status = 502


class GoogleAuthError(RDMError):
    code = "RDM-7002"
    message = "Google authentication failed"
    status = 401


# ── RDM-8xxx: System / Infrastructure ────────────────────────────────────


class SystemError(RDMError):
    code = "RDM-8001"
    message = "Internal system error"
    status = 500


class RequestTimeoutError(RDMError):
    code = "RDM-8002"
    message = "Request timed out"
    status = 504


class CachingError(RDMError):
    code = "RDM-8003"
    message = "Cache operation failed"
    status = 500


class DatabaseError(RDMError):
    code = "RDM-8004"
    message = "Database operation failed"
    status = 500


# ── RDM-9xxx: WebSocket ──────────────────────────────────────────────────


class WebSocketError(RDMError):
    code = "RDM-9001"
    message = "WebSocket error"
    status = 500


class WebSocketAuthError(RDMError):
    code = "RDM-9002"
    message = "WebSocket authentication failed"
    status = 401
