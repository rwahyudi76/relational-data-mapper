"""WebSocket endpoint for real-time job progress updates.

Clients connect to /ws/jobs/{job_id} to receive live progress.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from src.ws.manager import ws_manager

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["websocket"])


@router.websocket("/ws/jobs/{job_id}")
async def job_progress_ws(websocket: WebSocket, job_id: str) -> None:
    """WebSocket endpoint for streaming job progress updates.

    Protocol:
        - Server sends JSON messages:
            {"type": "progress", "data": {"processed": 500, "total": 1000, "percent": 50.0}}
            {"type": "status", "data": {"status": "completed"}}
            {"type": "error", "data": {"message": "Row transformation failed", "row": 42}}
        - Client can send:
            {"type": "cancel"} — request job cancellation
    """
    channel = f"job:{job_id}"

    # TODO: Validate JWT token from query param before accepting
    # token = websocket.query_params.get("token")
    # if not token or not validate_ws_token(token):
    #     await websocket.close(code=4001, reason="Unauthorized")
    #     return

    await ws_manager.connect(websocket, channel)
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "cancel":
                logger.info("ws_job_cancel_requested", job_id=job_id)
                # TODO: Trigger job cancellation via Celery
                await ws_manager.send_personal(
                    websocket,
                    {"type": "ack", "data": {"action": "cancel", "job_id": job_id}},
                )
            elif msg_type == "ping":
                await ws_manager.send_personal(websocket, {"type": "pong"})

    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception as exc:
        logger.error("ws_error", job_id=job_id, error=str(exc))
        ws_manager.disconnect(websocket)


@router.websocket("/ws/notifications")
async def notifications_ws(websocket: WebSocket) -> None:
    """WebSocket endpoint for user-level notifications."""
    # TODO: Extract user_id from JWT
    channel = "notifications:global"

    await ws_manager.connect(websocket, channel)
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") == "ping":
                await ws_manager.send_personal(websocket, {"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
