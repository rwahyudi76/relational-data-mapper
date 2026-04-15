"""WebSocket connection manager.

Manages active connections, grouped by channel (e.g., job:<id>).
Supports broadcasting to all connections in a channel.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import structlog
from fastapi import WebSocket, WebSocketDisconnect

logger = structlog.get_logger(__name__)


class ConnectionManager:
    """Manages WebSocket connections organized by channels."""

    def __init__(self) -> None:
        # channel -> set of active connections
        self._channels: dict[str, set[WebSocket]] = defaultdict(set)
        # websocket -> set of subscribed channels
        self._subscriptions: dict[WebSocket, set[str]] = defaultdict(set)

    async def connect(self, websocket: WebSocket, channel: str) -> None:
        """Accept a WebSocket and subscribe it to a channel."""
        await websocket.accept()
        self._channels[channel].add(websocket)
        self._subscriptions[websocket].add(channel)
        logger.info(
            "ws_connected",
            channel=channel,
            total_connections=len(self._channels[channel]),
        )

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket from all its channels."""
        channels = self._subscriptions.pop(websocket, set())
        for channel in channels:
            self._channels[channel].discard(websocket)
            if not self._channels[channel]:
                del self._channels[channel]
        logger.info("ws_disconnected", channels=list(channels))

    async def subscribe(self, websocket: WebSocket, channel: str) -> None:
        """Subscribe an existing connection to an additional channel."""
        self._channels[channel].add(websocket)
        self._subscriptions[websocket].add(channel)

    async def unsubscribe(self, websocket: WebSocket, channel: str) -> None:
        """Unsubscribe a connection from a channel."""
        self._channels[channel].discard(websocket)
        self._subscriptions[websocket].discard(channel)

    async def broadcast(self, channel: str, message: dict[str, Any]) -> None:
        """Send a message to all connections in a channel."""
        connections = self._channels.get(channel, set())
        if not connections:
            return

        payload = json.dumps(message, default=str)
        dead_connections: list[WebSocket] = []

        for websocket in connections:
            try:
                await websocket.send_text(payload)
            except (WebSocketDisconnect, RuntimeError):
                dead_connections.append(websocket)
            except Exception as exc:
                logger.warning("ws_send_error", channel=channel, error=str(exc))
                dead_connections.append(websocket)

        # Clean up dead connections
        for ws in dead_connections:
            self.disconnect(ws)

    async def send_personal(self, websocket: WebSocket, message: dict[str, Any]) -> None:
        """Send a message to a specific connection."""
        try:
            await websocket.send_text(json.dumps(message, default=str))
        except (WebSocketDisconnect, RuntimeError):
            self.disconnect(websocket)

    @property
    def active_connections(self) -> int:
        """Total number of unique active connections."""
        all_ws: set[WebSocket] = set()
        for conns in self._channels.values():
            all_ws.update(conns)
        return len(all_ws)

    @property
    def active_channels(self) -> list[str]:
        """List of channels with at least one connection."""
        return list(self._channels.keys())


# Singleton instance
ws_manager = ConnectionManager()
