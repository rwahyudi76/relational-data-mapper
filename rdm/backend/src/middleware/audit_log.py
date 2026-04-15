"""Audit log middleware — auto-log all state-changing HTTP requests.

Intercepts POST, PUT, PATCH, DELETE requests and creates an audit
entry with user context, IP, and request details.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from src.db.session import AsyncSessionFactory

logger = structlog.get_logger(__name__)

# Methods that indicate state changes
_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Paths to exclude from audit logging (health checks, metrics, etc.)
_EXCLUDED_PATHS = {
    "/health",
    "/ready",
    "/version",
    "/metrics",
    "/docs",
    "/redoc",
    "/openapi.json",
}


class AuditLogMiddleware(BaseHTTPMiddleware):
    """Automatically log state-changing requests to the audit table."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip non-state-changing methods
        if request.method not in _STATE_CHANGING_METHODS:
            return await call_next(request)

        # Skip excluded paths
        path = request.url.path
        if path in _EXCLUDED_PATHS or path.startswith("/api/v1/admin/memory"):
            return await call_next(request)

        # Execute the request
        response = await call_next(request)

        # Only log successful state changes (2xx)
        if 200 <= response.status_code < 300:
            try:
                await self._log_action(request, response)
            except Exception as exc:
                # Never let audit logging failure break the request
                logger.error("audit_middleware_error", error=str(exc), path=path)

        return response

    async def _log_action(self, request: Request, response: Response) -> None:
        """Create an audit log entry for the request."""
        from src.services.audit import create_audit_entry

        # Extract user ID from request state (set by auth middleware)
        user_id: uuid.UUID | None = getattr(request.state, "user_id", None)
        workspace_id: uuid.UUID | None = getattr(request.state, "workspace_id", None)
        correlation_id: str = getattr(request.state, "request_id", "unknown")

        # Determine action and resource from path
        action, resource_type, resource_id = _parse_path(request.method, request.url.path)

        # Get client IP
        ip_address = _get_client_ip(request)

        async with AsyncSessionFactory() as session:
            async with session.begin():
                await create_audit_entry(
                    session,
                    user_id=user_id,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    ip_address=ip_address,
                    user_agent=request.headers.get("user-agent"),
                    workspace_id=workspace_id,
                    metadata_extra={
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "correlation_id": correlation_id,
                    },
                )


def _parse_path(method: str, path: str) -> tuple[str, str, str | None]:
    """Extract action, resource_type, and resource_id from the URL path.

    Examples:
        POST /api/v1/connections       -> (create, connection, None)
        PUT  /api/v1/connections/abc    -> (update, connection, abc)
        DELETE /api/v1/mappings/xyz     -> (delete, mapping, xyz)
    """
    # Strip API prefix
    clean = path.removeprefix("/api/v1/").removeprefix("/api/").strip("/")
    parts = clean.split("/")

    # Map method to action
    action_map = {"POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete"}
    action = action_map.get(method, method.lower())

    resource_type = parts[0] if parts else "unknown"
    # Singularize (simple: remove trailing 's')
    if resource_type.endswith("s") and len(resource_type) > 2:
        resource_type = resource_type[:-1]

    resource_id = parts[1] if len(parts) > 1 else None

    return action, resource_type, resource_id


def _get_client_ip(request: Request) -> str | None:
    """Extract client IP, respecting X-Forwarded-For behind a proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None
