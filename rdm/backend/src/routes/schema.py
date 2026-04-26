"""Schema introspection, export/import, annotations, change detection, and history routes.

Endpoints:
    GET    /api/v1/databases/{id}/schema                 — introspect schema
    GET    /api/v1/databases/{id}/schema/export           — export as JSON or SQL
    POST   /api/v1/databases/{id}/schema/import           — import from JSON
    POST   /api/v1/databases/{id}/annotations             — set annotation
    GET    /api/v1/databases/{id}/annotations             — list annotations
    POST   /api/v1/databases/{id}/annotations/import-comments — import DB comments
    DELETE /api/v1/databases/{id}/annotations/{table}     — delete table annotation
    POST   /api/v1/databases/{id}/schema/check-changes    — detect schema changes
    GET    /api/v1/databases/{id}/schema/history           — list snapshots
    POST   /api/v1/databases/{id}/schema/history           — capture snapshot
    GET    /api/v1/databases/{id}/schema/history/{snap_id} — get snapshot
    POST   /api/v1/databases/{id}/schema/history/compare   — compare two snapshots
    POST   /api/v1/databases/{id}/execute-ddl              — execute DDL statements
    POST   /api/v1/databases/{id}/preview-ddl              — preview DDL
    POST   /api/v1/databases/{id}/explain                  — EXPLAIN query
    GET    /api/v1/databases/{id}/slow-queries              — detect slow queries
    GET    /api/v1/databases/{id}/index-suggestions         — suggest indexes
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from src.db.session import get_session
from src.services.db_connector import get_connection
from src.services.ddl_generator import (
    execute_ddl,
    preview_ddl,
)
from src.services.index_advisor import (
    detect_slow_queries,
    explain_query,
    suggest_indexes,
)
from src.services.introspector import introspect_schema
from src.services.schema_annotations import (
    delete_annotation,
    get_all_annotations,
    import_db_comments,
    set_annotation,
)
from src.services.schema_export import export_schema, import_schema_json
from src.services.schema_history import (
    capture_snapshot,
    compare_snapshots,
    get_snapshot,
    list_snapshots,
)
from src.services.schema_watcher import check_schema_changes

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.connection import DatabaseType

router = APIRouter(prefix="/databases/{connection_id}", tags=["schema"])
logger = structlog.get_logger(__name__)


# ── Request / Response models ─────────────────────────────────────────────


class AnnotationRequest(BaseModel):
    table_name: str
    column_name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    metadata: dict[str, Any] | None = None


class AnnotationResponse(BaseModel):
    connection_id: str
    table_name: str
    column_name: str | None
    description: str | None
    tags: list[str]
    metadata: dict[str, Any]
    created_at: str
    updated_at: str


class SchemaImportRequest(BaseModel):
    schema_data: dict[str, Any]


class DDLExecuteRequest(BaseModel):
    statements: list[str]


class DDLPreviewRequest(BaseModel):
    table_definition: dict[str, Any]
    db_type: DatabaseType


class ExplainRequest(BaseModel):
    query: str
    analyze: bool = False
    format: str = "text"


class SnapshotCaptureRequest(BaseModel):
    label: str | None = None


class SnapshotCompareRequest(BaseModel):
    snapshot_a: str
    snapshot_b: str


# ── Schema introspection ─────────────────────────────────────────────────


@router.get("/schema")
async def get_schema(
    connection_id: uuid.UUID,
    force_refresh: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Introspect the target database schema."""
    connection = await get_connection(session, connection_id)
    return await introspect_schema(connection, force_refresh=force_refresh)


# ── Schema export / import ───────────────────────────────────────────────


@router.get("/schema/export")
async def export_schema_endpoint(
    connection_id: uuid.UUID,
    format: str = Query(default="json", regex="^(json|sql)$"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Export schema as JSON or SQL DDL."""
    connection = await get_connection(session, connection_id)
    return await export_schema(connection, fmt=format)


@router.post("/schema/import")
async def import_schema_endpoint(
    connection_id: uuid.UUID,
    body: SchemaImportRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Import a schema from a JSON document."""
    # Validate connection exists (authorization check)
    await get_connection(session, connection_id)
    return await import_schema_json(body.schema_data)


# ── Schema annotations ──────────────────────────────────────────────────


@router.post("/annotations", response_model=AnnotationResponse)
async def create_annotation(
    connection_id: uuid.UUID,
    body: AnnotationRequest,
    session: AsyncSession = Depends(get_session),
) -> AnnotationResponse:
    """Add or update an annotation on a table or column."""
    await get_connection(session, connection_id)

    ann = await set_annotation(
        connection_id=connection_id,
        table_name=body.table_name,
        column_name=body.column_name,
        description=body.description,
        tags=body.tags,
        metadata=body.metadata,
    )
    return AnnotationResponse(
        connection_id=str(ann.connection_id),
        table_name=ann.table_name,
        column_name=ann.column_name,
        description=ann.description,
        tags=ann.tags,
        metadata=ann.metadata,
        created_at=ann.created_at.isoformat(),
        updated_at=ann.updated_at.isoformat(),
    )


@router.get("/annotations")
async def list_annotations(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """List all annotations for a connection."""
    await get_connection(session, connection_id)
    annotations = await get_all_annotations(connection_id)
    return {
        "items": [a.to_dict() for a in annotations],
        "total": len(annotations),
    }


@router.post("/annotations/import-comments")
async def import_comments_endpoint(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Import existing DB column comments as annotations."""
    connection = await get_connection(session, connection_id)
    return await import_db_comments(connection)


@router.delete("/annotations/{table_name}", status_code=204)
async def delete_table_annotation(
    connection_id: uuid.UUID,
    table_name: str,
    column_name: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Delete an annotation for a table or column."""
    await get_connection(session, connection_id)
    await delete_annotation(connection_id, table_name, column_name)


# ── Schema change detection ──────────────────────────────────────────────


@router.post("/schema/check-changes")
async def check_changes_endpoint(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Compare current schema against the last known snapshot."""
    connection = await get_connection(session, connection_id)
    return await check_schema_changes(connection)


# ── Schema history ────────────────────────────────────────────────────────


@router.get("/schema/history")
async def list_history_endpoint(
    connection_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """List schema snapshots for a connection."""
    await get_connection(session, connection_id)
    return await list_snapshots(connection_id, limit=limit, offset=offset)


@router.post("/schema/history", status_code=201)
async def capture_history_endpoint(
    connection_id: uuid.UUID,
    body: SnapshotCaptureRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Capture a new schema snapshot."""
    connection = await get_connection(session, connection_id)
    return await capture_snapshot(connection, label=body.label)


@router.get("/schema/history/{snapshot_id}")
async def get_history_endpoint(
    connection_id: uuid.UUID,
    snapshot_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get a specific schema snapshot."""
    await get_connection(session, connection_id)
    return await get_snapshot(connection_id, snapshot_id)


@router.post("/schema/history/compare")
async def compare_history_endpoint(
    connection_id: uuid.UUID,
    body: SnapshotCompareRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Compare two schema snapshots."""
    await get_connection(session, connection_id)
    return await compare_snapshots(connection_id, body.snapshot_a, body.snapshot_b)


# ── DDL generation / execution ───────────────────────────────────────────


@router.post("/preview-ddl")
async def preview_ddl_endpoint(
    connection_id: uuid.UUID,
    body: DDLPreviewRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Preview DDL without executing it."""
    await get_connection(session, connection_id)
    return preview_ddl(body.table_definition, body.db_type)


@router.post("/execute-ddl")
async def execute_ddl_endpoint(
    connection_id: uuid.UUID,
    body: DDLExecuteRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Execute DDL statements against the target database."""
    connection = await get_connection(session, connection_id)
    return await execute_ddl(connection, body.statements)


# ── Index advisor / query analysis ───────────────────────────────────────


@router.post("/explain")
async def explain_endpoint(
    connection_id: uuid.UUID,
    body: ExplainRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Run EXPLAIN on a query against the target database."""
    connection = await get_connection(session, connection_id)
    return await explain_query(
        connection, body.query, analyze=body.analyze, format=body.format
    )


@router.get("/slow-queries")
async def slow_queries_endpoint(
    connection_id: uuid.UUID,
    threshold_ms: float = Query(default=100, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Detect slow queries on the target database."""
    connection = await get_connection(session, connection_id)
    return await detect_slow_queries(connection, threshold_ms=threshold_ms, limit=limit)


@router.get("/index-suggestions")
async def index_suggestions_endpoint(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get index suggestions for the target database."""
    connection = await get_connection(session, connection_id)
    return await suggest_indexes(connection)
