"""Redis connection management with health check and connection pooling."""

from __future__ import annotations

from typing import Any

import redis.asyncio as aioredis
import structlog

from src.config import get_settings

logger = structlog.get_logger(__name__)

_redis_client: aioredis.Redis | None = None


async def init_redis() -> aioredis.Redis:
    """Initialize the Redis connection pool. Called during app startup."""
    global _redis_client
    settings = get_settings()

    _redis_client = aioredis.from_url(
        settings.REDIS_URL,
        encoding="utf-8",
        decode_responses=True,
        max_connections=50,
        socket_timeout=5,
        socket_connect_timeout=5,
        retry_on_timeout=True,
        health_check_interval=30,
    )

    # Verify connectivity
    await _redis_client.ping()
    logger.info("redis_connected", url=_mask_url(settings.REDIS_URL))
    return _redis_client


async def close_redis() -> None:
    """Close the Redis connection pool. Called during app shutdown."""
    global _redis_client
    if _redis_client:
        await _redis_client.close()
        _redis_client = None
        logger.info("redis_disconnected")


async def get_redis() -> aioredis.Redis:
    """Get the Redis client. Raises if not initialized."""
    if _redis_client is None:
        raise RuntimeError("Redis not initialized. Call init_redis() first.")
    return _redis_client


async def redis_health_check() -> dict[str, Any]:
    """Check Redis health and return status info."""
    try:
        if _redis_client is None:
            return {"status": "disconnected", "healthy": False}

        info = await _redis_client.info("server")
        await _redis_client.ping()
        return {
            "status": "connected",
            "healthy": True,
            "version": info.get("redis_version", "unknown"),
            "uptime_seconds": info.get("uptime_in_seconds", 0),
        }
    except Exception as exc:
        return {"status": "error", "healthy": False, "error": str(exc)}


def _mask_url(url: str) -> str:
    """Mask password in Redis URL for logging."""
    if "@" in url:
        prefix, rest = url.rsplit("@", 1)
        scheme_end = prefix.find("://")
        if scheme_end != -1:
            return f"{prefix[:scheme_end + 3]}***@{rest}"
    return url
