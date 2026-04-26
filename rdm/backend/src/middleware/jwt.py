"""JWT authentication middleware.

Responsibilities:
    - Decode and validate JWT from Authorization header
    - Inject current_user (id, email, claims) into request.state
    - Return 401 on expired or invalid tokens
    - Rate-limit auth endpoints to 5 req/min per IP
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from src.errors.base import AuthenticationError

if TYPE_CHECKING:
    from starlette.requests import Request

logger = structlog.get_logger(__name__)

# Paths that skip JWT validation entirely
_PUBLIC_PATHS: set[str] = {
    "/health",
    "/ready",
    "/version",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/verify-email",
    "/api/v1/auth/refresh",
}

# Prefixes that skip JWT (OAuth callbacks, webhooks)
_PUBLIC_PREFIXES: tuple[str, ...] = (
    "/api/v1/auth/social/",
    "/ws/",
)

# Auth endpoints subject to stricter rate limiting (5/min per IP)
_AUTH_RATE_LIMIT_PATHS: set[str] = {
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/refresh",
}

AUTH_RATE_LIMIT = 5
AUTH_RATE_WINDOW = 60  # seconds


class JWTAuthMiddleware(BaseHTTPMiddleware):
    """Validate JWT on every request that isn't explicitly public."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path

        # ── Auth-endpoint rate limiting (5/min per IP) ────────────
        if path in _AUTH_RATE_LIMIT_PATHS:
            blocked = await self._check_auth_rate_limit(request)
            if blocked:
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "RDM-6001",
                            "message": "Too many authentication attempts. Try again later.",
                        }
                    },
                )

        # ── Skip public paths ─────────────────────────────────────
        if path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES):
            return await call_next(request)

        # ── Extract Bearer token ──────────────────────────────────
        auth_header = request.headers.get("Authorization", "")
        api_key_header = request.headers.get("X-API-Key", "")

        if api_key_header:
            # API key auth — delegate to RBAC middleware
            request.state.auth_method = "api_key"
            request.state.api_key = api_key_header
            return await call_next(request)

        if not auth_header.startswith("Bearer "):
            return self._unauthorized("Missing or malformed Authorization header")

        token = auth_header[7:]  # Strip "Bearer "

        # ── Decode token ──────────────────────────────────────────
        try:
            from src.services.auth import decode_token

            payload = decode_token(token)
        except AuthenticationError:
            return self._unauthorized("Invalid or expired token")

        # ── Check JTI revocation ──────────────────────────────────
        jti = payload.get("jti")
        if jti:
            try:
                from src.cache.redis import get_redis

                redis = await get_redis()
                is_revoked = await redis.exists(f"rdm:revoked_jti:{jti}")
                if is_revoked:
                    return self._unauthorized("Token has been revoked")
            except Exception:
                pass  # Fail open if Redis unavailable

        # ── Inject user context ───────────────────────────────────
        request.state.user_id = payload.get("sub")
        request.state.user_email = payload.get("email")
        request.state.user_claims = payload
        request.state.auth_method = "jwt"

        return await call_next(request)

    @staticmethod
    async def _check_auth_rate_limit(request: Request) -> bool:
        """Return True if the caller exceeded auth rate limit (5/min)."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            ip = request.client.host if request.client else "unknown"
            key = f"rdm:auth_rate:{ip}"
            now = time.time()
            window_start = now - AUTH_RATE_WINDOW

            pipe = redis.pipeline()
            pipe.zremrangebyscore(key, 0, window_start)
            pipe.zadd(key, {str(now): now})
            pipe.zcard(key)
            pipe.expire(key, AUTH_RATE_WINDOW)
            results = await pipe.execute()

            count = results[2]
            if count > AUTH_RATE_LIMIT:
                logger.warning("auth_rate_limit_exceeded", ip=ip, count=count)
                return True
        except Exception as exc:
            logger.warning("auth_rate_limit_check_failed", error=str(exc))
        return False

    @staticmethod
    def _unauthorized(message: str) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={
                "error": {
                    "code": "RDM-1001",
                    "message": message,
                }
            },
        )
