"""Caching strategy helpers.

Provides decorators and utilities for common caching patterns:
    - Cache-aside (lazy loading)
    - Write-through
    - Cache invalidation by prefix
    - TTL management
"""

from __future__ import annotations

import functools
import hashlib
import json
from typing import TYPE_CHECKING, Any, TypeVar

import structlog

from src.cache.redis import get_redis

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)

T = TypeVar("T")

# Default TTLs by cache category
CACHE_TTLS = {
    "schema": 3600,      # 1 hour — DB schema introspection
    "connection": 1800,   # 30 min — connection metadata
    "mapping": 900,       # 15 min — mapping configs
    "user": 600,          # 10 min — user profiles
    "template": 7200,     # 2 hours — templates (rarely change)
    "default": 300,       # 5 min — everything else
}


def cache_key(*parts: str) -> str:
    """Build a namespaced cache key."""
    return "rdm:" + ":".join(str(p) for p in parts)


def cache_key_hash(*parts: str, **kwargs: Any) -> str:
    """Build a cache key with a hash of kwargs for complex queries."""
    base = cache_key(*parts)
    if kwargs:
        param_str = json.dumps(kwargs, sort_keys=True, default=str)
        param_hash = hashlib.md5(param_str.encode(), usedforsecurity=False).hexdigest()[:12]
        return f"{base}:{param_hash}"
    return base


async def cache_get(key: str) -> Any | None:
    """Get a value from cache, returning None on miss or error."""
    try:
        redis = await get_redis()
        raw = await redis.get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception as exc:
        logger.warning("cache_get_error", key=key, error=str(exc))
        return None


async def cache_set(key: str, value: Any, ttl: int | None = None) -> bool:
    """Set a value in cache with optional TTL."""
    try:
        redis = await get_redis()
        serialized = json.dumps(value, default=str)
        if ttl:
            await redis.set(key, serialized, ex=ttl)
        else:
            await redis.set(key, serialized, ex=CACHE_TTLS["default"])
        return True
    except Exception as exc:
        logger.warning("cache_set_error", key=key, error=str(exc))
        return False


async def cache_delete(key: str) -> bool:
    """Delete a cache key."""
    try:
        redis = await get_redis()
        await redis.delete(key)
        return True
    except Exception as exc:
        logger.warning("cache_delete_error", key=key, error=str(exc))
        return False


async def cache_invalidate_prefix(prefix: str) -> int:
    """Delete all cache keys matching a prefix using SCAN (non-blocking).

    Returns the count of deleted keys.
    """
    try:
        redis = await get_redis()
        pattern = f"{prefix}*"
        deleted = 0
        async for key in redis.scan_iter(match=pattern, count=100):
            await redis.delete(key)
            deleted += 1
        logger.info("cache_invalidated", prefix=prefix, deleted=deleted)
        return deleted
    except Exception as exc:
        logger.warning("cache_invalidate_error", prefix=prefix, error=str(exc))
        return 0


def cached(
    category: str = "default",
    ttl: int | None = None,
    key_prefix: str = "",
) -> Callable:  # type: ignore[type-arg]
    """Decorator for cache-aside pattern on async functions.

    Usage:
        @cached(category="schema", key_prefix="introspect")
        async def introspect_schema(connection_id: str) -> dict:
            ...
    """
    effective_ttl = ttl or CACHE_TTLS.get(category, CACHE_TTLS["default"])

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Build cache key from function name and arguments
            key_parts = [key_prefix or func.__name__]
            key_parts.extend(str(a) for a in args if not hasattr(a, "__dict__"))
            full_key = cache_key_hash(*key_parts, **kwargs)

            # Try cache
            cached_value = await cache_get(full_key)
            if cached_value is not None:
                return cached_value

            # Cache miss — execute function
            result = await func(*args, **kwargs)

            # Store in cache
            if result is not None:
                await cache_set(full_key, result, ttl=effective_ttl)

            return result

        # Expose cache key builder for manual invalidation
        wrapper.cache_key = lambda *a, **kw: cache_key_hash(  # type: ignore[attr-defined]
            key_prefix or func.__name__, *[str(x) for x in a], **kw
        )
        return wrapper

    return decorator
