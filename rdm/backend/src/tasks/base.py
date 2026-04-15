"""Base task class with retry logic, structured logging, and error handling.

All RDM Celery tasks should inherit from RDMTask.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from celery import Task
from celery.exceptions import MaxRetriesExceededError, SoftTimeLimitExceeded

from src.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)


class RDMTask(Task):
    """Base task with built-in logging, retries, and error hooks."""

    abstract = True
    autoretry_for = (Exception,)
    max_retries = 3
    retry_backoff = True
    retry_backoff_max = 600  # 10 minutes max backoff
    retry_jitter = True

    def before_start(self, task_id: str, args: tuple, kwargs: dict) -> None:  # type: ignore[override]
        """Log task start."""
        logger.info(
            "task_started",
            task_id=task_id,
            task_name=self.name,
            args_count=len(args),
        )

    def on_success(self, retval: Any, task_id: str, args: tuple, kwargs: dict) -> None:
        """Log task success."""
        logger.info(
            "task_succeeded",
            task_id=task_id,
            task_name=self.name,
        )

    def on_failure(
        self,
        exc: Exception,
        task_id: str,
        args: tuple,
        kwargs: dict,
        einfo: Any,
    ) -> None:
        """Log task failure."""
        logger.error(
            "task_failed",
            task_id=task_id,
            task_name=self.name,
            error=str(exc),
            error_type=type(exc).__name__,
        )

    def on_retry(
        self,
        exc: Exception,
        task_id: str,
        args: tuple,
        kwargs: dict,
        einfo: Any,
    ) -> None:
        """Log task retry."""
        logger.warning(
            "task_retrying",
            task_id=task_id,
            task_name=self.name,
            retry_count=self.request.retries,
            max_retries=self.max_retries,
            error=str(exc),
        )


@celery_app.task(bind=True, base=RDMTask, name="src.tasks.base.ping")
def ping(self: RDMTask) -> dict[str, str]:
    """Health check task — verifies the worker is running."""
    return {"status": "pong", "task_id": str(self.request.id)}
