"""Memory profiler service — tracemalloc-based memory monitoring.

Tracks memory usage of worker processes, identifies top allocations,
and alerts when memory exceeds configurable thresholds.
"""

from __future__ import annotations

import os
import tracemalloc
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────

DEFAULT_THRESHOLD_MB = 512
WARNING_THRESHOLD_PERCENT = 75
CRITICAL_THRESHOLD_PERCENT = 90
TOP_ALLOCATIONS = 20


@dataclass
class MemorySnapshot:
    """Point-in-time memory usage snapshot."""

    timestamp: str
    pid: int
    current_mb: float
    peak_mb: float
    threshold_mb: float
    status: str  # healthy, warning, critical
    top_allocations: list[dict[str, Any]] = field(default_factory=list)
    rss_mb: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "pid": self.pid,
            "current_mb": self.current_mb,
            "peak_mb": self.peak_mb,
            "threshold_mb": self.threshold_mb,
            "status": self.status,
            "rss_mb": self.rss_mb,
            "top_allocations": self.top_allocations,
        }


# ── Profiler control ────────────────────────────────────────────────────────


_is_tracing = False


def start_profiling(*, nframe: int = 25) -> bool:
    """Start tracemalloc if not already running."""
    global _is_tracing
    if _is_tracing:
        return False

    tracemalloc.start(nframe)
    _is_tracing = True
    logger.info("memory_profiling_started", nframe=nframe, pid=os.getpid())
    return True


def stop_profiling() -> bool:
    """Stop tracemalloc."""
    global _is_tracing
    if not _is_tracing:
        return False

    tracemalloc.stop()
    _is_tracing = False
    logger.info("memory_profiling_stopped", pid=os.getpid())
    return True


def is_profiling() -> bool:
    """Check if profiling is active."""
    return _is_tracing


# ── Snapshot ─────────────────────────────────────────────────────────────────


def take_snapshot(
    *,
    threshold_mb: float = DEFAULT_THRESHOLD_MB,
    top_n: int = TOP_ALLOCATIONS,
) -> MemorySnapshot:
    """Take a memory usage snapshot with top allocations.

    Works whether or not tracemalloc is running — falls back to
    resource.getrusage for RSS if tracemalloc is off.
    """
    now = datetime.now(timezone.utc).isoformat()
    pid = os.getpid()

    # RSS from OS
    rss_mb = _get_rss_mb()

    current_mb = 0.0
    peak_mb = 0.0
    top_allocs: list[dict[str, Any]] = []

    if tracemalloc.is_tracing():
        current, peak = tracemalloc.get_traced_memory()
        current_mb = current / (1024 * 1024)
        peak_mb = peak / (1024 * 1024)

        snapshot = tracemalloc.take_snapshot()
        stats = snapshot.statistics("lineno")

        for stat in stats[:top_n]:
            frame = stat.traceback[0] if stat.traceback else None
            top_allocs.append({
                "file": f"{frame.filename}:{frame.lineno}" if frame else "unknown",
                "size_kb": round(stat.size / 1024, 2),
                "count": stat.count,
            })

    # Determine status
    effective_mb = current_mb if current_mb > 0 else rss_mb
    usage_pct = (effective_mb / threshold_mb * 100) if threshold_mb > 0 else 0

    if usage_pct >= CRITICAL_THRESHOLD_PERCENT:
        status = "critical"
    elif usage_pct >= WARNING_THRESHOLD_PERCENT:
        status = "warning"
    else:
        status = "healthy"

    snap = MemorySnapshot(
        timestamp=now,
        pid=pid,
        current_mb=round(current_mb, 2),
        peak_mb=round(peak_mb, 2),
        threshold_mb=threshold_mb,
        status=status,
        rss_mb=round(rss_mb, 2),
        top_allocations=top_allocs,
    )

    if status != "healthy":
        logger.warning(
            "memory_threshold_alert",
            status=status,
            current_mb=snap.current_mb,
            rss_mb=snap.rss_mb,
            threshold_mb=threshold_mb,
            pid=pid,
        )

    return snap


def compare_snapshots(
    baseline: MemorySnapshot,
    current: MemorySnapshot,
) -> dict[str, Any]:
    """Compare two snapshots to detect memory growth."""
    delta_current = current.current_mb - baseline.current_mb
    delta_peak = current.peak_mb - baseline.peak_mb
    delta_rss = current.rss_mb - baseline.rss_mb

    return {
        "baseline_timestamp": baseline.timestamp,
        "current_timestamp": current.timestamp,
        "delta_current_mb": round(delta_current, 2),
        "delta_peak_mb": round(delta_peak, 2),
        "delta_rss_mb": round(delta_rss, 2),
        "growth_percent": round(
            (delta_current / max(baseline.current_mb, 0.01)) * 100, 2
        ),
        "possible_leak": delta_current > 50,  # Heuristic: >50MB growth
    }


# ── Helpers ──────────────────────────────────────────────────────────────────


def _get_rss_mb() -> float:
    """Get process RSS (Resident Set Size) in MB."""
    try:
        import resource
        rusage = resource.getrusage(resource.RUSAGE_SELF)
        # macOS returns bytes, Linux returns KB
        import sys
        if sys.platform == "darwin":
            return rusage.ru_maxrss / (1024 * 1024)
        return rusage.ru_maxrss / 1024
    except Exception:
        return 0.0


def get_gc_stats() -> dict[str, Any]:
    """Get garbage collector statistics."""
    import gc

    counts = gc.get_count()
    thresholds = gc.get_threshold()

    return {
        "enabled": gc.isenabled(),
        "counts": {"gen0": counts[0], "gen1": counts[1], "gen2": counts[2]},
        "thresholds": {"gen0": thresholds[0], "gen1": thresholds[1], "gen2": thresholds[2]},
        "frozen": gc.get_freeze_count() if hasattr(gc, "get_freeze_count") else None,
    }
