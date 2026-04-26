"""API Key management routes.

Endpoints:
    POST   /api/v1/workspaces/{id}/api-keys           — Create API key
    GET    /api/v1/workspaces/{id}/api-keys           — List API keys
    DELETE /api/v1/workspaces/{id}/api-keys/{key_id}  — Revoke API key
    POST   /api/v1/workspaces/{id}/api-keys/{key_id}/rotate — Rotate API key
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from src.db.session import get_session
from src.errors.base import AuthenticationError
from src.middleware.rbac import PermissionChecker

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/workspaces/{workspace_id}/api-keys", tags=["api-keys"])


# ── Schemas ───────────────────────────────────────────────────────────────


class CreateAPIKeyRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    role: str = Field("viewer", pattern="^(admin|editor|viewer)$")
    expires_in_days: int | None = Field(90, ge=1, le=365)


class APIKeyResponse(BaseModel):
    id: str
    key: str
    name: str
    role: str
    workspace_id: str
    expires_at: str | None = None
    message: str


class APIKeyListItem(BaseModel):
    id: str
    name: str
    role: str
    created_at: str | None = None
    expires_at: str | None = None
    last_used_at: str | None = None
    usage_count: int = 0
    is_active: bool = True


class MessageResponse(BaseModel):
    message: str


# ── Helpers ───────────────────────────────────────────────────────────────


def _get_user_id(request: Request) -> str:
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise AuthenticationError(message="Not authenticated", code="RDM-1001")
    return user_id


# ── Create API Key ────────────────────────────────────────────────────────


@router.post(
    "",
    status_code=201,
    response_model=APIKeyResponse,
    dependencies=[Depends(PermissionChecker("api_key:create"))],
)
async def create_api_key(
    workspace_id: UUID,
    body: CreateAPIKeyRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Create a new API key for the workspace.

    The plaintext key is returned ONCE in the response. Store it securely.
    """
    from src.services.api_keys import api_key_service

    user_id = _get_user_id(request)
    return await api_key_service.create_key(
        db,
        workspace_id=str(workspace_id),
        user_id=user_id,
        name=body.name,
        role=body.role,
        expires_in_days=body.expires_in_days,
    )


# ── List API Keys ────────────────────────────────────────────────────────


@router.get(
    "",
    response_model=list[APIKeyListItem],
    dependencies=[Depends(PermissionChecker("api_key:read"))],
)
async def list_api_keys(
    workspace_id: UUID,
) -> list[dict[str, Any]]:
    """List all API keys for the workspace (metadata only, no plaintext keys)."""
    from src.services.api_keys import api_key_service

    return await api_key_service.list_keys(workspace_id=str(workspace_id))


# ── Revoke API Key ───────────────────────────────────────────────────────


@router.delete(
    "/{key_id}",
    response_model=MessageResponse,
    dependencies=[Depends(PermissionChecker("api_key:revoke"))],
)
async def revoke_api_key(
    workspace_id: UUID,
    key_id: str,
) -> dict[str, str]:
    """Revoke an API key. This action is irreversible."""
    from src.services.api_keys import api_key_service

    return await api_key_service.revoke_key(
        key_id=key_id,
        workspace_id=str(workspace_id),
    )


# ── Rotate API Key ───────────────────────────────────────────────────────


@router.post(
    "/{key_id}/rotate",
    response_model=APIKeyResponse,
    dependencies=[Depends(PermissionChecker("api_key:create"))],
)
async def rotate_api_key(
    workspace_id: UUID,
    key_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Rotate an API key: revoke the old one and generate a new one."""
    from src.services.api_keys import api_key_service

    user_id = _get_user_id(request)
    return await api_key_service.rotate_key(
        db,
        key_id=key_id,
        workspace_id=str(workspace_id),
        user_id=user_id,
    )
