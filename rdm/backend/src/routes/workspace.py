"""Workspace routes — CRUD, members, invites, switching.

Endpoints:
    POST   /api/v1/workspaces                        — Create workspace
    GET    /api/v1/workspaces                        — List user's workspaces
    GET    /api/v1/workspaces/{id}                   — Get workspace details
    PUT    /api/v1/workspaces/{id}                   — Update workspace
    DELETE /api/v1/workspaces/{id}                   — Delete workspace
    POST   /api/v1/workspaces/{id}/switch            — Switch to workspace
    GET    /api/v1/workspaces/{id}/members           — List members
    POST   /api/v1/workspaces/{id}/members           — Invite member
    PUT    /api/v1/workspaces/{id}/members/{uid}     — Update member role
    DELETE /api/v1/workspaces/{id}/members/{uid}     — Remove member
    POST   /api/v1/workspaces/{id}/invites           — Send invite
    POST   /api/v1/workspaces/{id}/invites/bulk      — Bulk invite
    GET    /api/v1/workspaces/{id}/invites           — List pending invites
    DELETE /api/v1/workspaces/{id}/invites/{iid}     — Revoke invite
    POST   /api/v1/invites/accept                    — Accept invite
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field

from src.db.session import get_session
from src.errors.base import AuthenticationError
from src.middleware.rbac import PermissionChecker

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


# ── Schemas ───────────────────────────────────────────────────────────────


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None


class UpdateWorkspaceRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None


class InviteMemberRequest(BaseModel):
    email: EmailStr
    role: str = Field("viewer", pattern="^(admin|editor|viewer)$")


class BulkInviteRequest(BaseModel):
    emails: list[EmailStr] = Field(..., min_length=1, max_length=50)
    role: str = Field("viewer", pattern="^(admin|editor|viewer)$")


class UpdateRoleRequest(BaseModel):
    role: str = Field(..., pattern="^(admin|editor|viewer)$")


class AcceptInviteRequest(BaseModel):
    token: str


class MessageResponse(BaseModel):
    message: str


# ── Helpers ───────────────────────────────────────────────────────────────


def _get_user_id(request: Request) -> str:
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise AuthenticationError(message="Not authenticated", code="RDM-1001")
    return user_id


# ── Create Workspace ─────────────────────────────────────────────────────


@router.post("", status_code=201)
async def create_workspace(
    body: CreateWorkspaceRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Create a new workspace. The creator becomes the owner."""
    from src.services.workspace import workspace_service

    user_id = _get_user_id(request)
    return await workspace_service.create_workspace(
        db,
        name=body.name,
        description=body.description,
        owner_id=user_id,
    )


# ── List Workspaces ──────────────────────────────────────────────────────


@router.get("")
async def list_workspaces(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """List all workspaces the current user belongs to."""
    from src.services.workspace import workspace_service

    user_id = _get_user_id(request)
    return await workspace_service.list_user_workspaces(db, user_id=user_id)


# ── Get Workspace ────────────────────────────────────────────────────────


@router.get(
    "/{workspace_id}",
    dependencies=[Depends(PermissionChecker("workspace:read"))],
)
async def get_workspace(
    workspace_id: UUID,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get workspace details."""
    from src.services.workspace import workspace_service

    return await workspace_service.get_workspace(db, workspace_id=str(workspace_id))


# ── Update Workspace ─────────────────────────────────────────────────────


@router.put(
    "/{workspace_id}",
    dependencies=[Depends(PermissionChecker("workspace:update"))],
)
async def update_workspace(
    workspace_id: UUID,
    body: UpdateWorkspaceRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Update workspace name or description."""
    from src.services.workspace import workspace_service

    return await workspace_service.update_workspace(
        db,
        workspace_id=str(workspace_id),
        name=body.name,
        description=body.description,
    )


# ── Delete Workspace ─────────────────────────────────────────────────────


@router.delete(
    "/{workspace_id}",
    response_model=MessageResponse,
    dependencies=[Depends(PermissionChecker("workspace:delete"))],
)
async def delete_workspace(
    workspace_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Delete a workspace (soft-delete). Only the owner can do this."""
    from src.services.workspace import workspace_service

    user_id = _get_user_id(request)
    return await workspace_service.delete_workspace(
        db, workspace_id=str(workspace_id), user_id=user_id
    )


# ── Switch Workspace ─────────────────────────────────────────────────────


@router.post("/{workspace_id}/switch")
async def switch_workspace(
    workspace_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Switch to a workspace (verify membership, return context)."""
    from src.services.workspace import workspace_service

    user_id = _get_user_id(request)
    return await workspace_service.switch_workspace(
        db, user_id=user_id, workspace_id=str(workspace_id)
    )


# ── List Members ─────────────────────────────────────────────────────────


@router.get(
    "/{workspace_id}/members",
    dependencies=[Depends(PermissionChecker("workspace:read"))],
)
async def list_members(
    workspace_id: UUID,
    db: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """List all members of a workspace."""
    from src.services.workspace import workspace_service

    return await workspace_service.list_members(db, workspace_id=str(workspace_id))


# ── Invite Member ────────────────────────────────────────────────────────


@router.post(
    "/{workspace_id}/members",
    status_code=201,
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def invite_member(
    workspace_id: UUID,
    body: InviteMemberRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Invite a user to the workspace by email."""
    from src.services.workspace import workspace_service

    user_id = _get_user_id(request)
    return await workspace_service.invite_member(
        db,
        workspace_id=str(workspace_id),
        email=body.email,
        role=body.role,
        invited_by=user_id,
    )


# ── Update Member Role ───────────────────────────────────────────────────


@router.put(
    "/{workspace_id}/members/{user_id}",
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def update_member_role(
    workspace_id: UUID,
    user_id: UUID,
    body: UpdateRoleRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Change a member's role."""
    from src.services.workspace import workspace_service

    return await workspace_service.update_member_role(
        db,
        workspace_id=str(workspace_id),
        user_id=str(user_id),
        new_role=body.role,
    )


# ── Remove Member ────────────────────────────────────────────────────────


@router.delete(
    "/{workspace_id}/members/{member_user_id}",
    response_model=MessageResponse,
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def remove_member(
    workspace_id: UUID,
    member_user_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Remove a member from the workspace."""
    from src.services.workspace import workspace_service

    removed_by = _get_user_id(request)
    return await workspace_service.remove_member(
        db,
        workspace_id=str(workspace_id),
        user_id=str(member_user_id),
        removed_by=removed_by,
    )


# ── Send Invite (via invite service) ─────────────────────────────────────


@router.post(
    "/{workspace_id}/invites",
    status_code=201,
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def send_invite(
    workspace_id: UUID,
    body: InviteMemberRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Send an email invite with a magic link."""
    from src.services.invites import invite_service

    user_id = _get_user_id(request)
    return await invite_service.create_invite(
        db,
        workspace_id=str(workspace_id),
        email=body.email,
        role=body.role,
        invited_by=user_id,
    )


# ── Bulk Invite ──────────────────────────────────────────────────────────


@router.post(
    "/{workspace_id}/invites/bulk",
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def bulk_invite(
    workspace_id: UUID,
    body: BulkInviteRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Send invites to multiple emails at once."""
    from src.services.invites import invite_service

    user_id = _get_user_id(request)
    return await invite_service.bulk_invite(
        db,
        workspace_id=str(workspace_id),
        emails=body.emails,
        role=body.role,
        invited_by=user_id,
    )


# ── List Pending Invites ─────────────────────────────────────────────────


@router.get(
    "/{workspace_id}/invites",
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def list_invites(
    workspace_id: UUID,
) -> list[dict[str, Any]]:
    """List pending invites for a workspace."""
    from src.services.invites import invite_service

    return await invite_service.list_pending_invites(workspace_id=str(workspace_id))


# ── Revoke Invite ────────────────────────────────────────────────────────


@router.delete(
    "/{workspace_id}/invites/{invite_id}",
    response_model=MessageResponse,
    dependencies=[Depends(PermissionChecker("workspace:manage_members"))],
)
async def revoke_invite(
    workspace_id: UUID,
    invite_id: str,
) -> dict[str, str]:
    """Revoke a pending invite."""
    from src.services.invites import invite_service

    return await invite_service.revoke_invite(
        invite_id=invite_id,
        workspace_id=str(workspace_id),
    )


# ── Accept Invite (separate router — no workspace context needed) ────────

invite_router = APIRouter(prefix="/invites", tags=["invites"])


@invite_router.post("/accept")
async def accept_invite(
    body: AcceptInviteRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Accept a workspace invite using the magic link token."""
    from src.services.invites import invite_service

    user_id = _get_user_id(request)
    return await invite_service.accept_invite(
        db, token=body.token, user_id=user_id
    )
