"""Circuit breaker for external services.

Implements the circuit breaker pattern with three states:
closed (normal) -> open (failing) -> half-open (testing recovery).
"""

from __future__ import annotations

import asyncio
import time
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import structlog

from src.errors import ExternalServiceError

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)


class CircuitState(StrEnum):
    CLOSED = "closed"        # Normal operation — requests flow through
    OPEN = "open"            # Failures exceeded threshold — requests blocked
    HALF_OPEN = "half_open"  # Recovery test — limited requests allowed


class CircuitBreakerError(ExternalServiceError):
    """Raised when the circuit breaker is open."""

    def __init__(self, service_name: str, recovery_seconds: float) -> None:
        super().__init__(
            message=f"Circuit breaker OPEN for '{service_name}'. Retry in {recovery_seconds:.0f}s",
            error_code="RDM-7040",
        )


class CircuitBreaker:
    """Circuit breaker for a single external service.

    Config:
        failure_threshold: Consecutive failures before opening (default 5).
        recovery_timeout: Seconds before trying half-open (default 60).
        success_threshold: Consecutive successes in half-open before closing (default 2).
    """

    def __init__(
        self,
        service_name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        success_threshold: int = 2,
    ) -> None:
        self._name = service_name
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._success_threshold = success_threshold

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: float | None = None
        self._lock = asyncio.Lock()

        # Metrics
        self._total_calls = 0
        self._total_failures = 0
        self._total_blocked = 0

    @property
    def state(self) -> CircuitState:
        """Current circuit state (may transition from OPEN to HALF_OPEN)."""
        if self._state == CircuitState.OPEN and self._last_failure_time:
            elapsed = time.monotonic() - self._last_failure_time
            if elapsed >= self._recovery_timeout:
                return CircuitState.HALF_OPEN
        return self._state

    @property
    def metrics(self) -> dict[str, Any]:
        return {
            "service": self._name,
            "state": self.state.value,
            "failure_count": self._failure_count,
            "total_calls": self._total_calls,
            "total_failures": self._total_failures,
            "total_blocked": self._total_blocked,
        }

    async def call(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute a function through the circuit breaker.

        Raises:
            CircuitBreakerError if the circuit is OPEN.
        """
        async with self._lock:
            current_state = self.state

            if current_state == CircuitState.OPEN:
                remaining = self._recovery_timeout
                if self._last_failure_time:
                    remaining = max(
                        0,
                        self._recovery_timeout - (time.monotonic() - self._last_failure_time),
                    )
                self._total_blocked += 1
                logger.warning(
                    "circuit_breaker_blocked",
                    service=self._name,
                    retry_in=round(remaining, 1),
                )
                raise CircuitBreakerError(self._name, remaining)

            # Allow the call for CLOSED and HALF_OPEN
            self._total_calls += 1

        # Execute outside the lock
        try:
            result = await func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception:
            await self._on_failure()
            raise

    async def _on_success(self) -> None:
        """Record a successful call."""
        async with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self._success_threshold:
                    self._state = CircuitState.CLOSED
                    self._failure_count = 0
                    self._success_count = 0
                    logger.info("circuit_breaker_closed", service=self._name)
            else:
                # In CLOSED state, reset failure count on success
                self._failure_count = 0

    async def _on_failure(self) -> None:
        """Record a failed call."""
        async with self._lock:
            self._failure_count += 1
            self._total_failures += 1
            self._last_failure_time = time.monotonic()

            if self._state == CircuitState.HALF_OPEN:
                # Any failure in half-open goes back to open
                self._state = CircuitState.OPEN
                self._success_count = 0
                logger.warning("circuit_breaker_reopened", service=self._name)

            elif self._failure_count >= self._failure_threshold:
                self._state = CircuitState.OPEN
                logger.warning(
                    "circuit_breaker_opened",
                    service=self._name,
                    failures=self._failure_count,
                    threshold=self._failure_threshold,
                )

    async def reset(self) -> None:
        """Manually reset the circuit breaker to CLOSED."""
        async with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._success_count = 0
            self._last_failure_time = None
            logger.info("circuit_breaker_reset", service=self._name)


class CircuitBreakerRegistry:
    """Registry of circuit breakers keyed by service name."""

    def __init__(self) -> None:
        self._breakers: dict[str, CircuitBreaker] = {}

    def get_or_create(
        self,
        service_name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        success_threshold: int = 2,
    ) -> CircuitBreaker:
        """Get existing or create a new circuit breaker."""
        if service_name not in self._breakers:
            self._breakers[service_name] = CircuitBreaker(
                service_name=service_name,
                failure_threshold=failure_threshold,
                recovery_timeout=recovery_timeout,
                success_threshold=success_threshold,
            )
        return self._breakers[service_name]

    def get(self, service_name: str) -> CircuitBreaker | None:
        return self._breakers.get(service_name)

    def all_metrics(self) -> list[dict[str, Any]]:
        return [b.metrics for b in self._breakers.values()]


# Module-level singleton
circuit_breaker_registry = CircuitBreakerRegistry()
