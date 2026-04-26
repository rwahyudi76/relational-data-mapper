"""Server-Sent Events (SSE) streaming for job progress.

Lightweight alternative to WebSocket for one-way server-to-client data.
Clients subscribe to a job channel and receive real-time progress events.

Endpoints:
    GET /api/v1/sse/jobs/{job_id}  — stream progress for a specific job

Usage (client):
    const source = new EventSource('/api/v1/sse/jobs/<job-id>');
    source.onmessage = (event) => console.log(JSON.parse(event.data));
    source.addEventListener('progress', (e) => { ... });
    source.addEventListener('completed', (e) => { ... });
    source.addEventListener('error', (e) => { ... });
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from src.db.session import AsyncSessionFactory
from src.models.job import Job, JobStatus

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/sse", tags=["sse"])


async def _job_event_generator(
    job_id: uuid.UUID,
    request: Request,
    poll_interval: float = 1.0,
) -> AsyncGenerator[str, None]:
    """Generate SSE events for a job's progress.

    Polls the job record at the given interval and yields SSE-formatted events.
    Stops when the job reaches a terminal state or the client disconnects.
    """
    terminal_states = {
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
    last_progress: float = -1.0
    heartbeat_counter = 0

    try:
        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                logger.info("sse_client_disconnected", job_id=str(job_id))
                break

            # Fetch current job state
            async with AsyncSessionFactory() as session:
                result = await session.execute(
                    select(Job).where(Job.id == job_id)
                )
                job = result.scalar_one_or_none()

            if not job:
                yield _format_sse(
                    event="error",
                    data={"error": f"Job {job_id} not found"},
                )
                break

            progress = job.progress_percent
            status = job.status

            # Only send if progress changed or status changed
            if progress != last_progress or heartbeat_counter % 10 == 0:
                event_data = {
                    "job_id": str(job.id),
                    "status": status.value,
                    "total_rows": job.total_rows,
                    "processed_rows": job.processed_rows,
                    "failed_rows": job.failed_rows,
                    "skipped_rows": job.skipped_rows,
                    "progress_percent": progress,
                    "timestamp": datetime.now(UTC).isoformat(),
                }

                if status in terminal_states:
                    event_data["result_summary"] = job.result_summary
                    if job.error_message:
                        event_data["error_message"] = job.error_message

                event_name = (
                    status.value if status in terminal_states else "progress"
                )
                yield _format_sse(event=event_name, data=event_data)
                last_progress = progress

            # Stop on terminal state
            if status in terminal_states:
                logger.info(
                    "sse_stream_ended",
                    job_id=str(job_id),
                    status=status.value,
                )
                break

            heartbeat_counter += 1

            # Send heartbeat comment to keep connection alive
            if heartbeat_counter % 15 == 0:
                yield ": heartbeat\n\n"

            await asyncio.sleep(poll_interval)

    except asyncio.CancelledError:
        logger.info("sse_stream_cancelled", job_id=str(job_id))
    except Exception as exc:
        logger.error("sse_stream_error", job_id=str(job_id), error=str(exc))
        yield _format_sse(event="error", data={"error": str(exc)})


def _format_sse(
    event: str,
    data: dict[str, Any],
    event_id: str | None = None,
) -> str:
    """Format data as an SSE message.

    SSE format:
        event: <event-name>\n
        id: <optional-id>\n
        data: <json-payload>\n
        \n
    """
    lines: list[str] = []
    if event:
        lines.append(f"event: {event}")
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {json.dumps(data, default=str)}")
    lines.append("")  # Empty line to end event
    return "\n".join(lines) + "\n"


# ── Routes ───────────────────────────────────────────────────────────────


@router.get("/jobs/{job_id}")
async def stream_job_progress(
    job_id: uuid.UUID,
    request: Request,
) -> StreamingResponse:
    """Stream real-time job progress via Server-Sent Events.

    Connect using EventSource API:
        const source = new EventSource('/api/v1/sse/jobs/<job-id>');

    Events emitted:
        - progress: { job_id, status, processed_rows, total_rows, progress_percent }
        - completed: { job_id, status, result_summary }
        - failed: { job_id, status, error_message }
        - cancelled: { job_id, status }
        - error: { error }
    """
    logger.info("sse_stream_started", job_id=str(job_id))

    return StreamingResponse(
        _job_event_generator(job_id, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )


@router.get("/jobs/{job_id}/batch")
async def stream_batch_progress(
    job_id: uuid.UUID,
    request: Request,
) -> StreamingResponse:
    """Stream batch-level progress with more detail.

    Emits events per batch completion, useful for large jobs.
    """
    async def _batch_generator() -> AsyncGenerator[str, None]:
        terminal_states = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
        last_processed = 0

        while True:
            if await request.is_disconnected():
                break

            async with AsyncSessionFactory() as session:
                result = await session.execute(
                    select(Job).where(Job.id == job_id)
                )
                job = result.scalar_one_or_none()

            if not job:
                yield _format_sse(event="error", data={"error": "Job not found"})
                break

            if job.processed_rows > last_processed:
                batch_rows = job.processed_rows - last_processed
                yield _format_sse(
                    event="batch_complete",
                    data={
                        "job_id": str(job.id),
                        "batch_rows": batch_rows,
                        "processed_rows": job.processed_rows,
                        "total_rows": job.total_rows,
                        "failed_rows": job.failed_rows,
                        "progress_percent": job.progress_percent,
                    },
                )
                last_processed = job.processed_rows

            if job.status in terminal_states:
                yield _format_sse(
                    event=job.status.value,
                    data={
                        "job_id": str(job.id),
                        "status": job.status.value,
                        "result_summary": job.result_summary,
                    },
                )
                break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        _batch_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
