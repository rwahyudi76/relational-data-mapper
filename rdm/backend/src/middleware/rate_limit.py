"""Redis-backed rate limiting middleware.

Uses a sliding window counter per user (or IP for anonymous requests).
Default: 100 requests per minute per identity.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from src.config import get_settings
from src.errors.base import RateLimitError

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger(__name__)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window rate limiter backed by Redis."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip health checks
        if request.url.path in ("/health", "/ready", "/version"):
            return await call_next(request)

        settings = get_settings()
        limit = settings.RATE_LIMIT_PER_MINUTE
        window = 60  # seconds

        # Identify caller: authenticated user ID or client IP
        identity = _get_identity(request)
        key = f"rdm:rate_limit:{identity}"

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            now = time.time()
            window_start = now - window

            pipe = redis.pipeline()
            # Remove expired entries
            pipe.zremrangebyscore(key, 0, window_start)
            # Add current request
            pipe.zadd(key, {str(now): now})
            # Count requests in window
            pipe.zcard(key)
            # Set expiry on the key
            pipe.expire(key, window)
            results = await pipe.execute()

            request_count = results[2]

            # Build rate limit headers
            remaining = max(0, limit - request_count)
            reset_at = int(now + window)

            if request_count > limit:
                logger.warning(
                    "rate_limit_exceeded",
                    identity=identity,
                    count=request_count,
                    limit=limit,
                )
                raise RateLimitError(
                    f"Rate limit exceeded. Limit: {limit}/min",
                    detail={"retry_after": window},
                )

            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            response.headers["X-RateLimit-Reset"] = str(reset_at)
            return response

        except RateLimitError:
            raise
        except Exception as exc:
            # If Redis is down, allow the request (fail open)
            logger.warning("rate_limit_redis_error", error=str(exc))
            return await call_next(request)


def _get_identity(request: Request) -> str:
    """Extract identity from request: user ID if authenticated, else client IP."""
    # Check if user was set by auth middleware
    user = getattr(request.state, "user_id", None)
    if user:
        return f"user:{user}"
    # Fallback to IP
    if request.client:
        return f"ip:{request.client.host}"
    return "ip:unknown"
