"""Graceful shutdown handler.

Ensures in-flight requests complete, connections close cleanly,
and background tasks are drained before the process exits.
"""

from __future__ import annotations

import asyncio
import signal
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# Track active tasks
_active_tasks: set[asyncio.Task[Any]] = set()
_shutdown_event = asyncio.Event()


def track_task(task: asyncio.Task[Any]) -> None:
    """Register an async task for graceful shutdown tracking."""
    _active_tasks.add(task)
    task.add_done_callback(_active_tasks.discard)


def is_shutting_down() -> bool:
    """Check if shutdown has been signaled."""
    return _shutdown_event.is_set()


async def graceful_shutdown(
    *,
    drain_timeout: float = 30.0,
    cleanup_callbacks: list[Any] | None = None,
) -> None:
    """Execute graceful shutdown sequence.

    1. Signal shutdown to all components
    2. Wait for active tasks to complete (up to drain_timeout)
    3. Run cleanup callbacks (close DB, Redis, etc.)
    4. Cancel remaining tasks
    """
    logger.info("shutdown_initiated", active_tasks=len(_active_tasks))
    _shutdown_event.set()

    # Wait for active tasks to drain
    if _active_tasks:
        logger.info("shutdown_draining", count=len(_active_tasks), timeout=drain_timeout)
        done, pending = await asyncio.wait(
            _active_tasks,
            timeout=drain_timeout,
        )
        if pending:
            logger.warning("shutdown_cancelling_tasks", count=len(pending))
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    # Run cleanup callbacks
    if cleanup_callbacks:
        for callback in cleanup_callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback()
                else:
                    callback()
            except Exception as exc:
                logger.warning("shutdown_cleanup_error", callback=str(callback), error=str(exc))

    logger.info("shutdown_complete")


def setup_signal_handlers(loop: asyncio.AbstractEventLoop) -> None:
    """Register SIGTERM and SIGINT handlers for graceful shutdown."""
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(
            sig,
            lambda s=sig: asyncio.create_task(_handle_signal(s)),  # type: ignore[misc]
        )


async def _handle_signal(sig: signal.Signals) -> None:
    """Handle OS shutdown signal."""
    logger.info("signal_received", signal=sig.name)
    _shutdown_event.set()
