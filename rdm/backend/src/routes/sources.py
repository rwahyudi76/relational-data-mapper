"""Source routes — file upload, database query, API connector, cache management.

Endpoints:
    POST /api/v1/sources/upload               — Upload CSV/XLSX/JSON/XML file
    POST /api/v1/sources/upload/json           — Upload and parse JSON file
    POST /api/v1/sources/upload/xml            — Upload and parse XML file
    GET  /api/v1/sources/database/{id}/tables  — List tables in connected DB
    POST /api/v1/sources/database/{id}/query   — Execute read-only query
    POST /api/v1/sources/api                   — Fetch data from REST API
    POST /api/v1/sources/api/test              — Test REST API connection
    POST /api/v1/sources/{id}/cache/refresh    — Force-refresh cached data
    GET  /api/v1/sources/{id}/cache/status     — Check cache status
    GET  /api/v1/sources/{id}/staleness        — Check data staleness
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from src.services.api_connector import (
    APISourceConfig,
    AuthMethod,
    PaginationType,
    api_source_connector,
)
from src.services.db_source import db_source_connector
from src.services.file_parser import parse_csv, parse_xlsx
from src.services.file_security import validate_upload
from src.services.json_parser import parse_json
from src.services.source_cache import source_cache
from src.services.staleness_detector import staleness_detector
from src.services.xml_parser import parse_xml

if TYPE_CHECKING:
    from uuid import UUID

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["sources"])


# ── Request / Response schemas ────────────────────────────────────────────


class DatabaseQueryRequest(BaseModel):
    db_type: str = Field(..., description="postgresql or mysql")
    host: str
    port: int
    database: str
    username: str
    encrypted_password: str
    query: str = Field(..., description="SELECT query to execute")
    ssl_enabled: bool = False
    limit: int = Field(10000, ge=1, le=100000)


class APISourceRequest(BaseModel):
    url: str = Field(..., description="REST API URL")
    method: str = Field("GET", description="HTTP method (GET or POST)")
    headers: dict[str, str] | None = None
    query_params: dict[str, str] | None = None
    body: dict[str, Any] | None = None
    auth_method: str = Field("none", description="none, bearer, api_key_header, api_key_query, basic")
    auth_credentials: dict[str, str] | None = None
    pagination_type: str = Field("none", description="none, offset, cursor, page_number, link_header")
    pagination_config: dict[str, Any] | None = None
    json_path: str | None = Field(None, description="Dot-notation path to data array")
    max_rows: int = Field(10000, ge=1, le=100000)


class CacheRefreshRequest(BaseModel):
    connection_id: str
    sheet_id: str
    data: dict[str, Any]


# ── File upload endpoints ─────────────────────────────────────────────────


@router.post("/sources/upload")
async def upload_file(
    file: UploadFile = File(...),
    sheet_name: str | None = Form(None, description="Sheet name for XLSX files"),
    max_preview_rows: int = Form(500, ge=1, le=5000),
) -> dict[str, Any]:
    """Upload a CSV or XLSX file for parsing and type detection.

    Max file size: 50MB. Validates file extension, MIME type, magic bytes.
    """
    content = await file.read()

    # Security validation
    validation = validate_upload(
        filename=file.filename or "unknown",
        content=content,
        content_type=file.content_type,
    )

    ext = validation["extension"]

    if ext == "csv":
        result = parse_csv(content, max_preview_rows=max_preview_rows)
    elif ext == "xlsx":
        result = parse_xlsx(content, sheet_name=sheet_name, max_preview_rows=max_preview_rows)
    elif ext == "json":
        result = parse_json(content, max_preview_rows=max_preview_rows)
    elif ext == "xml":
        result = parse_xml(content, max_preview_rows=max_preview_rows)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")

    result["filename"] = validation["safe_filename"]
    result["size_bytes"] = validation["size_bytes"]

    logger.info(
        "file_uploaded",
        filename=validation["safe_filename"],
        extension=ext,
        rows=result.get("total_rows", 0),
    )

    return result


@router.post("/sources/upload/json")
async def upload_json_file(
    file: UploadFile = File(...),
    json_path: str | None = Form(None, description="Dot-notation path to data array"),
    max_preview_rows: int = Form(500, ge=1, le=5000),
) -> dict[str, Any]:
    """Upload a JSON file with optional JSON path extraction."""
    content = await file.read()

    validation = validate_upload(
        filename=file.filename or "data.json",
        content=content,
        content_type=file.content_type,
    )

    result = parse_json(content, json_path=json_path, max_preview_rows=max_preview_rows)
    result["filename"] = validation["safe_filename"]
    result["size_bytes"] = validation["size_bytes"]

    return result


@router.post("/sources/upload/xml")
async def upload_xml_file(
    file: UploadFile = File(...),
    xpath: str | None = Form(None, description="XPath expression to select record elements"),
    max_preview_rows: int = Form(500, ge=1, le=5000),
) -> dict[str, Any]:
    """Upload an XML file with optional XPath selector."""
    content = await file.read()

    validation = validate_upload(
        filename=file.filename or "data.xml",
        content=content,
        content_type=file.content_type,
    )

    result = parse_xml(content, xpath=xpath, max_preview_rows=max_preview_rows)
    result["filename"] = validation["safe_filename"]
    result["size_bytes"] = validation["size_bytes"]

    return result


# ── Database source endpoints ─────────────────────────────────────────────


@router.get("/sources/database/{connection_id}/tables")
async def list_database_tables(
    connection_id: UUID,
    db_type: str = Query(...),
    host: str = Query(...),
    port: int = Query(...),
    database: str = Query(...),
    username: str = Query(...),
    encrypted_password: str = Query(...),
    ssl_enabled: bool = Query(False),
) -> list[dict[str, str]]:
    """List all tables in a connected database."""
    return await db_source_connector.list_tables(
        db_type=db_type,
        host=host,
        port=port,
        database=database,
        username=username,
        encrypted_password=encrypted_password,
        ssl_enabled=ssl_enabled,
    )


@router.post("/sources/database/{connection_id}/query")
async def execute_database_query(
    connection_id: UUID,
    body: DatabaseQueryRequest,
) -> dict[str, Any]:
    """Execute a read-only SELECT query against a connected database."""
    return await db_source_connector.execute_query(
        db_type=body.db_type,
        host=body.host,
        port=body.port,
        database=body.database,
        username=body.username,
        encrypted_password=body.encrypted_password,
        query=body.query,
        ssl_enabled=body.ssl_enabled,
        limit=body.limit,
    )


# ── REST API source endpoints ─────────────────────────────────────────────


@router.post("/sources/api")
async def fetch_from_api(body: APISourceRequest) -> dict[str, Any]:
    """Fetch data from an external REST API with pagination support."""
    config = APISourceConfig(
        url=body.url,
        method=body.method,
        headers=body.headers,
        query_params=body.query_params,
        body=body.body,
        auth_method=AuthMethod(body.auth_method),
        auth_credentials=body.auth_credentials,
        pagination_type=PaginationType(body.pagination_type),
        pagination_config=body.pagination_config,
        json_path=body.json_path,
    )

    return await api_source_connector.fetch(config, max_rows=body.max_rows)


@router.post("/sources/api/test")
async def test_api_connection(body: APISourceRequest) -> dict[str, Any]:
    """Test a REST API connection without fetching full data."""
    config = APISourceConfig(
        url=body.url,
        method=body.method,
        headers=body.headers,
        auth_method=AuthMethod(body.auth_method),
        auth_credentials=body.auth_credentials,
    )

    return await api_source_connector.test_connection(config)


# ── Cache management endpoints ────────────────────────────────────────────


@router.post("/sources/{source_id}/cache/refresh")
async def refresh_source_cache(
    source_id: UUID,
    body: CacheRefreshRequest,
) -> dict[str, Any]:
    """Force-refresh cached source data."""
    success = await source_cache.refresh(
        connection_id=body.connection_id,
        sheet_id=body.sheet_id,
        fresh_data=body.data,
    )

    return {
        "refreshed": success,
        "source_id": str(source_id),
        "connection_id": body.connection_id,
        "sheet_id": body.sheet_id,
    }


@router.get("/sources/{source_id}/cache/status")
async def get_cache_status(
    source_id: UUID,
    connection_id: str = Query(...),
    sheet_id: str = Query(...),
) -> dict[str, Any]:
    """Check cache status for a source."""
    metadata = await source_cache.get_metadata(connection_id, sheet_id)
    return metadata or {"exists": False, "ttl_seconds": 0}


@router.get("/sources/{source_id}/staleness")
async def check_staleness(
    source_id: UUID,
    connection_id: str = Query(...),
    sheet_id: str = Query(...),
) -> dict[str, Any]:
    """Check whether cached source data is stale."""
    result = await staleness_detector.check_ttl_staleness(connection_id, sheet_id)
    return result.to_dict()
