"""Source data caching service.

Caches fetched source data in Redis with TTL-based expiration.
Supports manual refresh and content-hash-based invalidation.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import structlog

from src.cache.redis import get_redis
from src.errors import CachingError

logger = structlog.get_logger(__name__)

DEFAULT_TTL_SECONDS = 1800  # 30 minutes
CACHE_KEY_PREFIX = "rdm:source_cache"


def _build_cache_key(connection_id: str, sheet_id: str, extra_hash: str = "") -> str:
    """Build a deterministic cache key.

    Format: rdm:source_cache:{connection_id}:{sheet_id}:{content_hash}
    """
    parts = [CACHE_KEY_PREFIX, connection_id, sheet_id]
    if extra_hash:
        parts.append(extra_hash)
    return ":".join(parts)


def compute_content_hash(data: Any) -> str:
    """Compute a SHA-256 hash of the data for cache invalidation."""
    serialized = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode()).hexdigest()[:16]


class SourceCacheService:
    """Redis-backed cache for source data."""

    def __init__(self, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds

    async def get(
        self,
        connection_id: str,
        sheet_id: str,
        content_hash: str = "",
    ) -> dict[str, Any] | None:
        """Retrieve cached source data.

        Returns:
            Cached data dict or None if not found / expired.
        """
        try:
            redis = await get_redis()
            key = _build_cache_key(connection_id, sheet_id, content_hash)
            raw = await redis.get(key)

            if raw is None:
                logger.debug("cache_miss", key=key)
                return None

            logger.debug("cache_hit", key=key)
            return json.loads(raw)

        except RuntimeError:
            # Redis not initialized — degrade gracefully
            logger.warning("cache_unavailable", reason="Redis not initialized")
            return None
        except Exception as exc:
            logger.error("cache_get_failed", error=str(exc))
            return None

    async def set(
        self,
        connection_id: str,
        sheet_id: str,
        data: dict[str, Any],
        content_hash: str = "",
        ttl: int | None = None,
    ) -> bool:
        """Store source data in cache.

        Args:
            connection_id: Source connection identifier.
            sheet_id: Sheet or table identifier.
            data: Data to cache.
            content_hash: Optional content hash for the key.
            ttl: Override default TTL in seconds.

        Returns:
            True if stored successfully.
        """
        try:
            redis = await get_redis()
            key = _build_cache_key(connection_id, sheet_id, content_hash)
            serialized = json.dumps(data, default=str)

            await redis.set(key, serialized, ex=ttl or self._ttl)
            logger.debug("cache_set", key=key, ttl=ttl or self._ttl)
            return True

        except RuntimeError:
            logger.warning("cache_unavailable", reason="Redis not initialized")
            return False
        except Exception as exc:
            logger.error("cache_set_failed", error=str(exc))
            return False

    async def invalidate(
        self,
        connection_id: str,
        sheet_id: str = "*",
    ) -> int:
        """Invalidate cached data for a connection (or specific sheet).

        Uses SCAN to find matching keys (safe for production).

        Returns:
            Number of keys deleted.
        """
        try:
            redis = await get_redis()
            pattern = _build_cache_key(connection_id, sheet_id)
            if sheet_id == "*":
                pattern = f"{CACHE_KEY_PREFIX}:{connection_id}:*"

            deleted = 0
            async for key in redis.scan_iter(match=pattern, count=100):
                await redis.delete(key)
                deleted += 1

            logger.info("cache_invalidated", connection_id=connection_id, keys_deleted=deleted)
            return deleted

        except RuntimeError:
            logger.warning("cache_unavailable", reason="Redis not initialized")
            return 0
        except Exception as exc:
            logger.error("cache_invalidate_failed", error=str(exc))
            return 0

    async def refresh(
        self,
        connection_id: str,
        sheet_id: str,
        fresh_data: dict[str, Any],
    ) -> bool:
        """Force-refresh: invalidate old entry, store new data.

        Returns:
            True if refresh succeeded.
        """
        await self.invalidate(connection_id, sheet_id)
        content_hash = compute_content_hash(fresh_data)
        return await self.set(connection_id, sheet_id, fresh_data, content_hash)

    async def get_metadata(
        self,
        connection_id: str,
        sheet_id: str,
    ) -> dict[str, Any] | None:
        """Get TTL and existence info for a cached entry.

        Returns:
            Dict with 'exists', 'ttl_seconds' or None.
        """
        try:
            redis = await get_redis()
            pattern = f"{CACHE_KEY_PREFIX}:{connection_id}:{sheet_id}*"

            async for key in redis.scan_iter(match=pattern, count=1):
                ttl = await redis.ttl(key)
                return {
                    "exists": True,
                    "ttl_seconds": ttl if ttl > 0 else 0,
                    "cache_key": key,
                }

            return {"exists": False, "ttl_seconds": 0}

        except Exception:
            return None


# Module-level singleton
source_cache = SourceCacheService()
