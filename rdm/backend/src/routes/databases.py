"""Database connection management routes.

Endpoints:
    POST   /api/v1/databases              — create a new target DB connection
    GET    /api/v1/databases              — list connections for a workspace
    GET    /api/v1/databases/{id}         — get connection details
    POST   /api/v1/databases/{id}/test    — test a connection
    DELETE /api/v1/databases/{id}         — soft-delete a connection
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from src.db.session import get_session
from src.models.connection import ConnectionRole, DatabaseType
from src.services.db_connector import (
    create_connection,
    delete_connection,
    get_connection,
    list_connections,
    test_connection,
)

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/databases", tags=["databases"])
logger = structlog.get_logger(__name__)


# ── Request / Response schemas ────────────────────────────────────────────


class CreateConnectionRequest(BaseModel):
    """Request body for creating a database connection."""

    workspace_id: uuid.UUID
    name: str = Field(..., min_length=1, max_length=255)
    db_type: DatabaseType
    host: str = Field(..., min_length=1, max_length=512)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str = Field(..., min_length=1, max_length=255)
    username: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1)
    role: ConnectionRole = ConnectionRole.SOURCE
    description: str | None = None
    ssl_enabled: bool = False
    ssh_tunnel_config: dict[str, Any] | None = None
    extra_params: dict[str, Any] | None = None


class ConnectionResponse(BaseModel):
    """Serialized connection — never exposes password."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str | None
    db_type: str
    role: str
    host: str
    port: int
    database_name: str
    username: str
    ssl_enabled: bool
    ssh_tunnel_config: dict[str, Any] | None
    extra_params: dict[str, Any] | None
    created_at: str
    updated_at: str

    model_config = {"from_attributes": True}


class ConnectionTestResponse(BaseModel):
    """Result of a connection test."""

    status: str
    database_type: str
    version: str
    tested_at: str


class ConnectionListResponse(BaseModel):
    """Wrapper for a list of connections."""

    items: list[ConnectionResponse]
    total: int


# ── Helpers ───────────────────────────────────────────────────────────────


def _serialize_connection(conn: Any) -> ConnectionResponse:
    """Map a Connection ORM instance to its response model."""
    return ConnectionResponse(
        id=conn.id,
        workspace_id=conn.workspace_id,
        name=conn.name,
        description=conn.description,
        db_type=conn.db_type.value,
        role=conn.role.value,
        host=conn.host,
        port=conn.port,
        database_name=conn.database_name,
        username=conn.username,
        ssl_enabled=conn.ssl_enabled,
        ssh_tunnel_config=conn.ssh_tunnel_config,
        extra_params=conn.extra_params,
        created_at=conn.created_at.isoformat(),
        updated_at=conn.updated_at.isoformat(),
    )


# ── Routes ────────────────────────────────────────────────────────────────


@router.post("", response_model=ConnectionResponse, status_code=201)
async def create_database_connection(
    body: CreateConnectionRequest,
    session: AsyncSession = Depends(get_session),
) -> ConnectionResponse:
    """Create a new target database connection with encrypted credentials."""
    conn = await create_connection(
        session,
        workspace_id=body.workspace_id,
        name=body.name,
        db_type=body.db_type,
        host=body.host,
        port=body.port,
        database_name=body.database_name,
        username=body.username,
        password=body.password,
        role=body.role,
        description=body.description,
        ssl_enabled=body.ssl_enabled,
        ssh_tunnel_config=body.ssh_tunnel_config,
        extra_params=body.extra_params,
    )
    return _serialize_connection(conn)


@router.get("", response_model=ConnectionListResponse)
async def list_database_connections(
    workspace_id: uuid.UUID = Query(..., description="Filter by workspace"),
    session: AsyncSession = Depends(get_session),
) -> ConnectionListResponse:
    """List all active database connections for a workspace."""
    connections = await list_connections(session, workspace_id)
    return ConnectionListResponse(
        items=[_serialize_connection(c) for c in connections],
        total=len(connections),
    )


@router.get("/{connection_id}", response_model=ConnectionResponse)
async def get_database_connection(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> ConnectionResponse:
    """Get details for a single database connection."""
    conn = await get_connection(session, connection_id)
    return _serialize_connection(conn)


@router.post("/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_database_connection(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> ConnectionTestResponse:
    """Test connectivity to a target database."""
    conn = await get_connection(session, connection_id)
    result = await test_connection(conn)
    return ConnectionTestResponse(**result)


@router.delete("/{connection_id}", status_code=204)
async def delete_database_connection(
    connection_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> None:
    """Soft-delete a database connection."""
    await delete_connection(session, connection_id)
