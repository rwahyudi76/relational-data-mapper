"""Input sanitization middleware.

Strips dangerous HTML/JS from string values in JSON request bodies.
Uses bleach for sanitization.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import bleach
import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger(__name__)

# Tags and attributes that are allowed (none by default for API inputs)
ALLOWED_TAGS: list[str] = []
ALLOWED_ATTRIBUTES: dict[str, list[str]] = {}


class InputSanitizationMiddleware(BaseHTTPMiddleware):
    """Sanitize string fields in JSON request bodies to prevent XSS."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        content_type = request.headers.get("content-type", "")

        if (
            request.method in {"POST", "PUT", "PATCH"}
            and "application/json" in content_type
        ):
            try:
                body = await request.body()
                if body:
                    data = json.loads(body)
                    sanitized = _sanitize_value(data)
                    # Replace the request body with sanitized data
                    request._body = json.dumps(sanitized).encode()  # type: ignore[attr-defined]
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Let the request through — validation will catch bad JSON
                pass
            except Exception as exc:
                logger.warning("sanitization_error", error=str(exc))

        return await call_next(request)


def _sanitize_value(value: Any) -> Any:
    """Recursively sanitize string values in a data structure."""
    if isinstance(value, str):
        return bleach.clean(value, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES, strip=True)
    elif isinstance(value, dict):
        return {k: _sanitize_value(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value
