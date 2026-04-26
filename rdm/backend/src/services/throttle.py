"""Speed Throttling — control execution speed with rate limiting.

Provides:
    - Control rows/sec processing rate
    - Configurable batch delay
    - Predefined profiles: gentle (100 rows/s), moderate (500), aggressive (2000)
    - Dynamic throttle adjustment

Usage:
    throttle = Throttle.from_profile("moderate")
    for batch in batches:
        await throttle.wait(batch_size=500)
        process(batch)
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class ThrottleProfile(StrEnum):
    GENTLE = "gentle"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"
    UNLIMITED = "unlimited"


# Predefined profiles: rows_per_second, batch_delay_ms
PROFILES: dict[ThrottleProfile, tuple[float, float]] = {
    ThrottleProfile.GENTLE: (100.0, 100.0),
    ThrottleProfile.MODERATE: (500.0, 20.0),
    ThrottleProfile.AGGRESSIVE: (2000.0, 5.0),
    ThrottleProfile.UNLIMITED: (0.0, 0.0),  # No throttling
}


@dataclass
class ThrottleStats:
    """Statistics from throttling."""

    total_wait_ms: float = 0.0
    total_rows: int = 0
    effective_rps: float = 0.0
    waits_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_wait_ms": round(self.total_wait_ms, 2),
            "total_rows": self.total_rows,
            "effective_rps": round(self.effective_rps, 1),
            "waits_count": self.waits_count,
        }


class Throttle:
    """Controls execution speed with rate limiting."""

    def __init__(
        self,
        rows_per_second: float = 0.0,
        batch_delay_ms: float = 0.0,
    ) -> None:
        """Initialize throttle.

        Args:
            rows_per_second: Max rows per second (0 = unlimited).
            batch_delay_ms: Fixed delay between batches in milliseconds.
        """
        self._rps = max(0.0, rows_per_second)
        self._batch_delay = max(0.0, batch_delay_ms)
        self._last_batch_time: float = 0.0
        self._rows_in_window: int = 0
        self._window_start: float = 0.0
        self._stats = ThrottleStats()
        self._start_time = time.monotonic()

    @classmethod
    def from_profile(cls, profile: str | ThrottleProfile) -> Throttle:
        """Create a Throttle from a predefined profile."""
        if isinstance(profile, str):
            try:
                profile = ThrottleProfile(profile)
            except ValueError:
                logger.warning(
                    "unknown_throttle_profile",
                    profile=profile,
                    using="moderate",
                )
                profile = ThrottleProfile.MODERATE

        rps, delay = PROFILES[profile]
        return cls(rows_per_second=rps, batch_delay_ms=delay)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Throttle:
        """Create a Throttle from a config dict.

        Config keys: profile, rows_per_second, batch_delay_ms.
        Profile takes precedence if provided.
        """
        profile = config.get("profile")
        if profile:
            return cls.from_profile(profile)

        return cls(
            rows_per_second=config.get("rows_per_second", 0),
            batch_delay_ms=config.get("batch_delay_ms", 0),
        )

    async def wait(self, batch_size: int = 1) -> float:
        """Wait if necessary to respect the throttle rate.

        Args:
            batch_size: Number of rows in the current batch.

        Returns:
            Actual wait time in milliseconds (0 if no wait needed).
        """
        self._stats.total_rows += batch_size
        wait_ms = 0.0

        # Fixed batch delay
        if self._batch_delay > 0:
            await asyncio.sleep(self._batch_delay / 1000)
            wait_ms += self._batch_delay

        # Rate limiting
        if self._rps > 0:
            now = time.monotonic()

            if self._window_start == 0:
                self._window_start = now
                self._rows_in_window = batch_size
            else:
                self._rows_in_window += batch_size
                elapsed = now - self._window_start
                expected_time = self._rows_in_window / self._rps

                if elapsed < expected_time:
                    sleep_time = expected_time - elapsed
                    await asyncio.sleep(sleep_time)
                    wait_ms += sleep_time * 1000

                # Reset window every 10 seconds to avoid drift
                if elapsed > 10.0:
                    self._window_start = time.monotonic()
                    self._rows_in_window = 0

        if wait_ms > 0:
            self._stats.total_wait_ms += wait_ms
            self._stats.waits_count += 1

        self._last_batch_time = time.monotonic()
        return wait_ms

    def adjust_rate(self, new_rps: float) -> None:
        """Dynamically adjust the throttle rate.

        Args:
            new_rps: New rows-per-second limit (0 = unlimited).
        """
        old_rps = self._rps
        self._rps = max(0.0, new_rps)
        # Reset window to apply immediately
        self._window_start = 0.0
        self._rows_in_window = 0
        logger.info(
            "throttle_adjusted",
            old_rps=old_rps,
            new_rps=self._rps,
        )

    @property
    def stats(self) -> ThrottleStats:
        """Get current throttle statistics."""
        elapsed = time.monotonic() - self._start_time
        if elapsed > 0:
            self._stats.effective_rps = self._stats.total_rows / elapsed
        return self._stats

    @property
    def rows_per_second(self) -> float:
        return self._rps

    @property
    def batch_delay_ms(self) -> float:
        return self._batch_delay

    @property
    def is_unlimited(self) -> bool:
        return self._rps == 0 and self._batch_delay == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows_per_second": self._rps,
            "batch_delay_ms": self._batch_delay,
            "is_unlimited": self.is_unlimited,
            "stats": self.stats.to_dict(),
        }
