"""Request size limiting middleware."""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from src.config import get_settings
from src.errors.base import ValidationError

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject requests exceeding the configured max body size.

    Default limits:
        - Regular requests: 10 MB
        - Upload endpoints: 50 MB
    """

    UPLOAD_PATHS = {"/api/v1/uploads", "/api/v1/imports"}

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        content_length = request.headers.get("content-length")

        if content_length:
            size = int(content_length)
            is_upload = any(request.url.path.startswith(p) for p in self.UPLOAD_PATHS)
            max_size = settings.max_upload_size_bytes if is_upload else settings.max_request_size_bytes

            if size > max_size:
                limit_mb = max_size / (1024 * 1024)
                raise ValidationError(
                    f"Request body too large. Maximum allowed: {limit_mb:.0f} MB",
                    code="RDM-5004",
                    status=413,
                    detail={"max_bytes": max_size, "received_bytes": size},
                )

        return await call_next(request)
