"""Stale data detection and cache invalidation.

Detects whether cached source data is stale by comparing:
- ETag / Last-Modified headers (HTTP sources)
- Content hash (all sources)
- Timestamp-based staleness thresholds
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import structlog

from src.services.source_cache import source_cache, compute_content_hash

logger = structlog.get_logger(__name__)

DEFAULT_STALENESS_THRESHOLD_MINUTES = 30


class StalenessResult:
    """Result of a staleness check."""

    def __init__(
        self,
        is_stale: bool,
        reason: str,
        cached_hash: str | None = None,
        current_hash: str | None = None,
        cached_etag: str | None = None,
        current_etag: str | None = None,
        last_modified: str | None = None,
        checked_at: datetime | None = None,
    ) -> None:
        self.is_stale = is_stale
        self.reason = reason
        self.cached_hash = cached_hash
        self.current_hash = current_hash
        self.cached_etag = cached_etag
        self.current_etag = current_etag
        self.last_modified = last_modified
        self.checked_at = checked_at or datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_stale": self.is_stale,
            "reason": self.reason,
            "cached_hash": self.cached_hash,
            "current_hash": self.current_hash,
            "cached_etag": self.cached_etag,
            "current_etag": self.current_etag,
            "last_modified": self.last_modified,
            "checked_at": self.checked_at.isoformat(),
        }


class StalenessDetector:
    """Detects whether cached data is stale."""

    async def check_http_staleness(
        self,
        url: str,
        cached_etag: str | None = None,
        cached_last_modified: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> StalenessResult:
        """Check staleness of an HTTP resource using ETag / Last-Modified.

        Sends a conditional GET (HEAD) request with If-None-Match / If-Modified-Since.

        Returns:
            StalenessResult indicating whether the data has changed.
        """
        request_headers = dict(headers or {})

        if cached_etag:
            request_headers["If-None-Match"] = cached_etag
        if cached_last_modified:
            request_headers["If-Modified-Since"] = cached_last_modified

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.head(url, headers=request_headers)

            if response.status_code == 304:
                # Not Modified — data is fresh
                return StalenessResult(
                    is_stale=False,
                    reason="Server returned 304 Not Modified",
                    cached_etag=cached_etag,
                    current_etag=response.headers.get("ETag"),
                    last_modified=response.headers.get("Last-Modified"),
                )

            # Response is 200 or other — data may have changed
            current_etag = response.headers.get("ETag")
            current_last_modified = response.headers.get("Last-Modified")

            if cached_etag and current_etag:
                is_stale = cached_etag != current_etag
                reason = "ETag changed" if is_stale else "ETag matches"
            elif cached_last_modified and current_last_modified:
                is_stale = cached_last_modified != current_last_modified
                reason = "Last-Modified changed" if is_stale else "Last-Modified matches"
            else:
                is_stale = True
                reason = "No cache validators available — assuming stale"

            return StalenessResult(
                is_stale=is_stale,
                reason=reason,
                cached_etag=cached_etag,
                current_etag=current_etag,
                last_modified=current_last_modified,
            )

        except Exception as exc:
            logger.error("staleness_check_failed", url=url, error=str(exc))
            return StalenessResult(
                is_stale=True,
                reason=f"Staleness check failed: {exc}",
            )

    async def check_content_staleness(
        self,
        connection_id: str,
        sheet_id: str,
        current_data: dict[str, Any] | list[Any],
    ) -> StalenessResult:
        """Check staleness by comparing content hashes.

        Compares the hash of new data against the hash stored in cache.

        Returns:
            StalenessResult indicating whether data has changed.
        """
        current_hash = compute_content_hash(current_data)

        # Check if we have cached data
        cached = await source_cache.get(connection_id, sheet_id)

        if cached is None:
            return StalenessResult(
                is_stale=True,
                reason="No cached data found",
                current_hash=current_hash,
            )

        cached_hash = compute_content_hash(cached)

        is_stale = cached_hash != current_hash

        return StalenessResult(
            is_stale=is_stale,
            reason="Content hash changed" if is_stale else "Content hash matches — data is fresh",
            cached_hash=cached_hash,
            current_hash=current_hash,
        )

    async def check_ttl_staleness(
        self,
        connection_id: str,
        sheet_id: str,
        threshold_minutes: int = DEFAULT_STALENESS_THRESHOLD_MINUTES,
    ) -> StalenessResult:
        """Check staleness based on cache TTL.

        Returns:
            StalenessResult based on remaining TTL.
        """
        metadata = await source_cache.get_metadata(connection_id, sheet_id)

        if metadata is None or not metadata.get("exists"):
            return StalenessResult(
                is_stale=True,
                reason="No cached data found",
            )

        ttl = metadata.get("ttl_seconds", 0)
        if ttl <= 0:
            return StalenessResult(
                is_stale=True,
                reason="Cache TTL expired",
            )

        # If TTL is very low, warn about upcoming staleness
        threshold_seconds = threshold_minutes * 60
        if ttl < 60:  # Less than 1 minute remaining
            return StalenessResult(
                is_stale=True,
                reason=f"Cache expires in {ttl}s — effectively stale",
            )

        return StalenessResult(
            is_stale=False,
            reason=f"Cache has {ttl}s remaining (threshold: {threshold_seconds}s)",
        )

    async def auto_invalidate_if_stale(
        self,
        connection_id: str,
        sheet_id: str,
        current_data: dict[str, Any] | list[Any],
    ) -> bool:
        """Check content staleness and invalidate cache if stale.

        Returns:
            True if cache was invalidated.
        """
        result = await self.check_content_staleness(connection_id, sheet_id, current_data)

        if result.is_stale:
            await source_cache.invalidate(connection_id, sheet_id)
            logger.info(
                "stale_data_invalidated",
                connection_id=connection_id,
                sheet_id=sheet_id,
                reason=result.reason,
            )
            return True

        return False


# Module-level singleton
staleness_detector = StalenessDetector()
