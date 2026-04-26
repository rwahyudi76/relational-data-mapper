"""Idempotency key middleware for safe request retries.

Clients send X-Idempotency-Key on POST/PUT/PATCH requests.
The first response is cached in Redis for 24h. Subsequent requests
with the same key return the cached response without re-executing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from src.errors.base import IdempotencyConflictError

if TYPE_CHECKING:
    from starlette.requests import Request

logger = structlog.get_logger(__name__)

IDEMPOTENT_METHODS = {"POST", "PUT", "PATCH"}
CACHE_TTL = 86400  # 24 hours


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """Deduplicate mutating requests using X-Idempotency-Key header."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in IDEMPOTENT_METHODS:
            return await call_next(request)

        idempotency_key = request.headers.get("X-Idempotency-Key")
        if not idempotency_key:
            return await call_next(request)

        cache_key = f"rdm:idempotency:{idempotency_key}"

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()

            # Check if we already have a cached response
            cached = await redis.get(cache_key)
            if cached:
                cached_data = json.loads(cached)
                # Check if the original request is still being processed
                if cached_data.get("status") == "processing":
                    raise IdempotencyConflictError(
                        "A request with this idempotency key is already being processed"
                    )

                logger.info("idempotency_cache_hit", key=idempotency_key)
                return Response(
                    content=cached_data["body"],
                    status_code=cached_data["status_code"],
                    media_type=cached_data.get("media_type", "application/json"),
                )

            # Mark as processing
            await redis.set(
                cache_key,
                json.dumps({"status": "processing"}),
                ex=60,  # Short TTL for processing marker
            )

            # Execute the request
            response = await call_next(request)

            # Cache successful responses (2xx)
            if 200 <= response.status_code < 300:
                body = b""
                async for chunk in response.body_iterator:  # type: ignore[attr-defined]
                    body += chunk if isinstance(chunk, bytes) else chunk.encode()

                cached_response = {
                    "status_code": response.status_code,
                    "body": body.decode(),
                    "media_type": response.media_type,
                }
                await redis.set(cache_key, json.dumps(cached_response), ex=CACHE_TTL)

                # Return a new response since we consumed the body
                return Response(
                    content=body,
                    status_code=response.status_code,
                    media_type=response.media_type,
                    headers=dict(response.headers),
                )
            else:
                # Remove processing marker for non-success responses
                await redis.delete(cache_key)

            return response

        except IdempotencyConflictError:
            raise
        except Exception as exc:
            # Fail open — if Redis is down, just process the request
            logger.warning("idempotency_error", error=str(exc))
            return await call_next(request)
