"""Token-bucket rate limiter for Google Sheets API.

Google Sheets API quota: 300 requests per minute per project (default).
This limiter ensures we stay within bounds and handles 429 responses
with exponential backoff.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import TYPE_CHECKING, Any, TypeVar

import structlog

from src.errors import RateLimitError

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)

T = TypeVar("T")


class TokenBucketRateLimiter:
    """Async token-bucket rate limiter.

    Tokens refill at a constant rate. Each API call consumes one token.
    If no tokens are available, the caller waits until one is available.
    """

    def __init__(
        self,
        max_tokens: int = 250,
        refill_rate: float = 250 / 60.0,  # tokens per second
        max_wait_seconds: float = 30.0,
    ) -> None:
        """Initialize the rate limiter.

        Args:
            max_tokens: Maximum bucket capacity.
            refill_rate: Tokens added per second.
            max_wait_seconds: Maximum time to wait for a token before raising.
        """
        self._max_tokens = max_tokens
        self._refill_rate = refill_rate
        self._max_wait = max_wait_seconds
        self._tokens = float(max_tokens)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()
        self._request_queue: deque[asyncio.Event] = deque()

    async def acquire(self, tokens: int = 1) -> None:
        """Acquire tokens, waiting if necessary.

        Raises RateLimitError if the wait would exceed max_wait_seconds.
        """
        async with self._lock:
            self._refill()

            if self._tokens >= tokens:
                self._tokens -= tokens
                return

            # Calculate wait time
            deficit = tokens - self._tokens
            wait_time = deficit / self._refill_rate

            if wait_time > self._max_wait:
                raise RateLimitError(
                    message=f"Google API rate limit — would need to wait {wait_time:.1f}s (max {self._max_wait:.1f}s)",
                    error_code="RDM-6010",
                )

        # Wait outside the lock
        logger.debug("rate_limiter_waiting", wait_seconds=round(wait_time, 2))
        await asyncio.sleep(wait_time)

        async with self._lock:
            self._refill()
            self._tokens = max(0, self._tokens - tokens)

    def _refill(self) -> None:
        """Refill tokens based on elapsed time."""
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(
            self._max_tokens,
            self._tokens + elapsed * self._refill_rate,
        )
        self._last_refill = now

    @property
    def available_tokens(self) -> float:
        """Current available tokens (approximate, no lock)."""
        elapsed = time.monotonic() - self._last_refill
        return min(
            self._max_tokens,
            self._tokens + elapsed * self._refill_rate,
        )


class ExponentialBackoff:
    """Exponential backoff handler for 429/5xx responses."""

    def __init__(
        self,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        max_retries: int = 5,
        backoff_factor: float = 2.0,
    ) -> None:
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._max_retries = max_retries
        self._backoff_factor = backoff_factor

    async def execute(
        self,
        func: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Execute a function with exponential backoff on retryable errors.

        Retries on:
            - 429 Too Many Requests
            - 500, 502, 503, 504 Server Errors

        Args:
            func: Async callable to execute.
            *args, **kwargs: Passed to func.

        Returns:
            Result of func.
        """
        last_exception: Exception | None = None
        delay = self._base_delay

        for attempt in range(self._max_retries + 1):
            try:
                result = await func(*args, **kwargs)

                # If the result is an httpx Response, check status
                if hasattr(result, "status_code"):
                    if result.status_code == 429:
                        retry_after = result.headers.get("Retry-After")
                        if retry_after:
                            delay = min(float(retry_after), self._max_delay)
                        raise _RetryableError(f"429 Too Many Requests (attempt {attempt + 1})")

                    if result.status_code in (500, 502, 503, 504):
                        raise _RetryableError(f"{result.status_code} Server Error (attempt {attempt + 1})")

                return result

            except _RetryableError as exc:
                last_exception = exc
                if attempt < self._max_retries:
                    logger.warning(
                        "backoff_retry",
                        attempt=attempt + 1,
                        delay=round(delay, 2),
                        reason=str(exc),
                    )
                    await asyncio.sleep(delay)
                    delay = min(delay * self._backoff_factor, self._max_delay)
                else:
                    break

        raise RateLimitError(
            message=f"Max retries ({self._max_retries}) exceeded for Google API: {last_exception}",
            error_code="RDM-6011",
        )


class _RetryableError(Exception):
    """Internal marker for retryable errors."""

    pass


# Module-level singletons
google_rate_limiter = TokenBucketRateLimiter(max_tokens=250, refill_rate=250 / 60.0)
google_backoff = ExponentialBackoff(base_delay=1.0, max_delay=60.0, max_retries=5)
