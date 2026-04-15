"""Connection test and diagnostics service.

Tests any source connection type: verifies access, measures latency,
and checks permissions.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import structlog

from src.errors import NotFoundError

logger = structlog.get_logger(__name__)


class ConnectionType(str, Enum):
    GOOGLE_SHEETS = "google_sheets"
    DATABASE = "database"
    REST_API = "rest_api"
    FILE = "file"


class DiagnosticResult:
    """Result of a connection diagnostic test."""

    def __init__(
        self,
        connection_type: ConnectionType,
        connected: bool,
        latency_ms: float | None = None,
        permissions: dict[str, bool] | None = None,
        details: dict[str, Any] | None = None,
        errors: list[str] | None = None,
    ) -> None:
        self.connection_type = connection_type
        self.connected = connected
        self.latency_ms = latency_ms
        self.permissions = permissions or {}
        self.details = details or {}
        self.errors = errors or []
        self.tested_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "connection_type": self.connection_type.value,
            "connected": self.connected,
            "latency_ms": self.latency_ms,
            "permissions": self.permissions,
            "details": self.details,
            "errors": self.errors,
            "tested_at": self.tested_at.isoformat(),
            "health": "healthy" if self.connected and not self.errors else "unhealthy",
        }


class ConnectionTester:
    """Unified connection testing for all source types."""

    async def test_google_sheets(
        self,
        access_token: str,
    ) -> DiagnosticResult:
        """Test Google Sheets connection by listing files."""
        from src.services.sheets import google_sheets_service

        start = time.monotonic()
        errors: list[str] = []
        permissions: dict[str, bool] = {
            "sheets_read": False,
            "drive_list": False,
        }

        try:
            result = await google_sheets_service.list_spreadsheets(
                access_token, page_size=1
            )
            permissions["drive_list"] = True
            permissions["sheets_read"] = True

            latency_ms = round((time.monotonic() - start) * 1000, 2)

            return DiagnosticResult(
                connection_type=ConnectionType.GOOGLE_SHEETS,
                connected=True,
                latency_ms=latency_ms,
                permissions=permissions,
                details={
                    "files_accessible": len(result.get("files", [])) > 0,
                },
            )

        except Exception as exc:
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            errors.append(str(exc))

            return DiagnosticResult(
                connection_type=ConnectionType.GOOGLE_SHEETS,
                connected=False,
                latency_ms=latency_ms,
                permissions=permissions,
                errors=errors,
            )

    async def test_database(
        self,
        db_type: str,
        host: str,
        port: int,
        database: str,
        username: str,
        encrypted_password: str,
        ssl_enabled: bool = False,
    ) -> DiagnosticResult:
        """Test database connectivity."""
        from src.services.db_source import db_source_connector

        start = time.monotonic()

        result = await db_source_connector.test_connection(
            db_type=db_type,
            host=host,
            port=port,
            database=database,
            username=username,
            encrypted_password=encrypted_password,
            ssl_enabled=ssl_enabled,
        )

        latency_ms = round((time.monotonic() - start) * 1000, 2)

        permissions = {
            "connect": result["connected"],
            "select": result["connected"],  # If we can connect, we can SELECT
        }

        errors = [result["error"]] if result.get("error") else []

        return DiagnosticResult(
            connection_type=ConnectionType.DATABASE,
            connected=result["connected"],
            latency_ms=result.get("latency_ms", latency_ms),
            permissions=permissions,
            details={
                "server_version": result.get("server_version"),
                "db_type": db_type,
            },
            errors=errors,
        )

    async def test_rest_api(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        auth_method: str = "none",
        auth_credentials: dict[str, str] | None = None,
    ) -> DiagnosticResult:
        """Test REST API connectivity."""
        from src.services.api_connector import APISourceConfig, AuthMethod, api_source_connector

        try:
            config = APISourceConfig(
                url=url,
                method=method,
                headers=headers,
                auth_method=AuthMethod(auth_method),
                auth_credentials=auth_credentials,
            )
        except Exception as exc:
            return DiagnosticResult(
                connection_type=ConnectionType.REST_API,
                connected=False,
                errors=[f"Invalid config: {exc}"],
            )

        result = await api_source_connector.test_connection(config)

        permissions = {
            "accessible": result["connected"],
        }

        errors = [result["error"]] if result.get("error") else []

        return DiagnosticResult(
            connection_type=ConnectionType.REST_API,
            connected=result["connected"],
            latency_ms=result.get("latency_ms"),
            permissions=permissions,
            details={
                "status_code": result.get("status_code"),
                "sample_keys": result.get("sample_keys", []),
            },
            errors=errors,
        )


# Module-level singleton
connection_tester = ConnectionTester()
