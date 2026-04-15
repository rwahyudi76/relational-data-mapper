"""Celery application configuration.

Usage:
    celery -A src.tasks.celery_app worker --loglevel=info
    celery -A src.tasks.celery_app flower
"""

from __future__ import annotations

from celery import Celery

from src.config import get_settings

settings = get_settings()

celery_app = Celery(
    "rdm",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",

    # Timezone
    timezone="UTC",
    enable_utc=True,

    # Task behavior
    task_track_started=True,
    task_time_limit=3600,       # Hard limit: 1 hour
    task_soft_time_limit=3300,  # Soft limit: 55 minutes
    task_acks_late=True,        # Ack after execution (at-least-once)
    task_reject_on_worker_lost=True,

    # Retry
    task_default_retry_delay=60,
    task_max_retries=3,

    # Worker
    worker_prefetch_multiplier=1,  # Fair scheduling
    worker_max_tasks_per_child=1000,  # Prevent memory leaks
    worker_max_memory_per_child=512_000,  # 512MB per worker

    # Result backend
    result_expires=86400,  # 24 hours

    # Queue routing
    task_routes={
        "src.tasks.migration.*": {"queue": "migration"},
        "src.tasks.validation.*": {"queue": "validation"},
        "src.tasks.notification.*": {"queue": "notification"},
    },

    # Autodiscover tasks
    include=[
        "src.tasks.base",
        "src.tasks.etl_task",
    ],
)
