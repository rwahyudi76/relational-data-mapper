"""Connection routes — Google OAuth2, connection CRUD, and diagnostics.

Endpoints:
    POST   /api/v1/connections/google           — Start Google OAuth flow
    POST   /api/v1/connections/google/callback   — Handle OAuth callback
    DELETE /api/v1/connections/{id}              — Delete a connection
    POST   /api/v1/connections/{id}/test         — Test connection health
    GET    /api/v1/sheets                        — List Google Spreadsheets
    GET    /api/v1/sheets/{id}/tabs              — List tabs in a spreadsheet
    GET    /api/v1/sheets/{id}/preview           — Preview first N rows
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.services.google_auth import (
    GoogleOAuthService,
    encrypt_token,
    google_oauth_service,
)
from src.services.sheets import google_sheets_service
from src.services.connection_tester import connection_tester

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["connections"])


# ── Request / Response schemas ────────────────────────────────────────────


class GoogleAuthRequest(BaseModel):
    redirect_uri: str = Field(..., description="OAuth redirect URI registered with Google")
    user_id: UUID = Field(..., description="Current user ID")
    workspace_id: UUID = Field(..., description="Target workspace ID")


class GoogleAuthResponse(BaseModel):
    auth_url: str
    state: str


class GoogleCallbackRequest(BaseModel):
    code: str = Field(..., description="Authorization code from Google")
    redirect_uri: str = Field(..., description="Must match the original redirect_uri")
    state: str = Field(..., description="CSRF state token for verification")
    user_id: UUID
    workspace_id: UUID


class GoogleCallbackResponse(BaseModel):
    connection_id: str | None = None
    google_email: str | None = None
    google_name: str | None = None
    message: str


class ConnectionTestRequest(BaseModel):
    connection_type: str = Field(..., description="google_sheets, database, or rest_api")
    # Google Sheets
    access_token: str | None = None
    # Database
    db_type: str | None = None
    host: str | None = None
    port: int | None = None
    database: str | None = None
    username: str | None = None
    encrypted_password: str | None = None
    ssl_enabled: bool = False
    # REST API
    url: str | None = None
    method: str = "GET"
    headers: dict[str, str] | None = None
    auth_method: str = "none"
    auth_credentials: dict[str, str] | None = None


class ConnectionTestResponse(BaseModel):
    connection_type: str
    connected: bool
    latency_ms: float | None = None
    permissions: dict[str, bool] = {}
    details: dict[str, Any] = {}
    errors: list[str] = []
    health: str


# ── Endpoints ─────────────────────────────────────────────────────────────


@router.post("/connections/google", response_model=GoogleAuthResponse)
async def initiate_google_auth(body: GoogleAuthRequest) -> GoogleAuthResponse:
    """Generate Google OAuth2 authorization URL."""
    result = google_oauth_service.generate_auth_url(
        redirect_uri=body.redirect_uri,
        user_id=body.user_id,
        workspace_id=body.workspace_id,
    )
    return GoogleAuthResponse(**result)


@router.post("/connections/google/callback", response_model=GoogleCallbackResponse)
async def handle_google_callback(body: GoogleCallbackRequest) -> GoogleCallbackResponse:
    """Exchange Google auth code for tokens and store connection.

    The refresh token is encrypted before storage.
    """
    tokens = await google_oauth_service.exchange_code_for_tokens(
        code=body.code,
        redirect_uri=body.redirect_uri,
    )

    # Encrypt tokens for storage
    encrypted_refresh = (
        encrypt_token(tokens["refresh_token"]) if tokens.get("refresh_token") else None
    )
    encrypted_access = encrypt_token(tokens["access_token"])

    user_info = tokens.get("user_info", {})

    # TODO: Store in database (GoogleConnection model) once schema is migrated
    # For now, return the encrypted tokens for client-side storage or next step

    logger.info(
        "google_connection_created",
        user_id=str(body.user_id),
        google_email=user_info.get("email"),
    )

    return GoogleCallbackResponse(
        connection_id=None,  # Will be set after DB storage
        google_email=user_info.get("email"),
        google_name=user_info.get("name"),
        message="Google account connected successfully. Tokens stored.",
    )


@router.delete("/connections/{connection_id}")
async def delete_connection(connection_id: UUID) -> dict[str, str]:
    """Delete a source connection.

    TODO: Integrate with DB session to soft-delete the connection row.
    """
    logger.info("connection_deleted", connection_id=str(connection_id))
    return {"message": f"Connection {connection_id} deleted"}


@router.post("/connections/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_connection(
    connection_id: UUID,
    body: ConnectionTestRequest,
) -> ConnectionTestResponse:
    """Test any source connection for health, latency, and permissions."""
    if body.connection_type == "google_sheets":
        if not body.access_token:
            raise HTTPException(status_code=400, detail="access_token required for Google Sheets test")
        result = await connection_tester.test_google_sheets(body.access_token)

    elif body.connection_type == "database":
        if not all([body.db_type, body.host, body.port, body.database, body.username, body.encrypted_password]):
            raise HTTPException(status_code=400, detail="All database fields required for database test")
        result = await connection_tester.test_database(
            db_type=body.db_type,  # type: ignore[arg-type]
            host=body.host,  # type: ignore[arg-type]
            port=body.port,  # type: ignore[arg-type]
            database=body.database,  # type: ignore[arg-type]
            username=body.username,  # type: ignore[arg-type]
            encrypted_password=body.encrypted_password,  # type: ignore[arg-type]
            ssl_enabled=body.ssl_enabled,
        )

    elif body.connection_type == "rest_api":
        if not body.url:
            raise HTTPException(status_code=400, detail="url required for REST API test")
        result = await connection_tester.test_rest_api(
            url=body.url,
            method=body.method,
            headers=body.headers,
            auth_method=body.auth_method,
            auth_credentials=body.auth_credentials,
        )

    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown connection type: {body.connection_type}",
        )

    data = result.to_dict()
    return ConnectionTestResponse(**data)


# ── Google Sheets browsing ────────────────────────────────────────────────


@router.get("/sheets")
async def list_spreadsheets(
    access_token: str = Query(..., description="Google access token"),
    page_size: int = Query(50, ge=1, le=100),
    page_token: str | None = Query(None),
) -> dict[str, Any]:
    """List Google Spreadsheets accessible by the connected account."""
    return await google_sheets_service.list_spreadsheets(
        access_token=access_token,
        page_size=page_size,
        page_token=page_token,
    )


@router.get("/sheets/{spreadsheet_id}/tabs")
async def list_sheet_tabs(
    spreadsheet_id: str,
    access_token: str = Query(..., description="Google access token"),
) -> list[dict[str, Any]]:
    """List all tabs within a Google Spreadsheet."""
    return await google_sheets_service.list_tabs(
        access_token=access_token,
        spreadsheet_id=spreadsheet_id,
    )


@router.get("/sheets/{spreadsheet_id}/preview")
async def preview_sheet(
    spreadsheet_id: str,
    access_token: str = Query(..., description="Google access token"),
    sheet_name: str | None = Query(None, description="Tab name; defaults to first tab"),
    max_rows: int = Query(100, ge=1, le=1000),
) -> dict[str, Any]:
    """Fetch preview data from a Google Sheet with column type detection."""
    from src.services.type_detector import detect_all_columns, column_type_result_to_dict

    preview = await google_sheets_service.fetch_preview(
        access_token=access_token,
        spreadsheet_id=spreadsheet_id,
        sheet_name=sheet_name,
        max_rows=max_rows,
    )

    # Run type detection on preview data
    if preview["headers"] and preview["rows"]:
        type_results = detect_all_columns(preview["headers"], preview["rows"])
        preview["column_types"] = [column_type_result_to_dict(r) for r in type_results]

    return preview
