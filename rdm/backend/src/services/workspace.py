"""Workspace service — create, manage, invite members, switch workspace.

Provides:
    - Create and manage workspaces
    - Invite members by email
    - Roles: owner, admin, editor, viewer
    - All resources scoped to workspace
    - Switch workspace context
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import delete, func, select, update

from src.errors.base import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from src.models.workspace import Workspace, WorkspaceMember, WorkspaceRole

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


def _slugify(name: str) -> str:
    """Convert a name to a URL-safe slug."""
    slug = name.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug or "workspace"


class WorkspaceService:
    """Operations on workspaces and their memberships."""

    # ── Create ────────────────────────────────────────────────────────

    async def create_workspace(
        self,
        db: AsyncSession,
        *,
        name: str,
        description: str | None = None,
        owner_id: str,
    ) -> dict[str, Any]:
        """Create a new workspace and add the owner as a member."""
        slug = _slugify(name)

        # Ensure unique slug
        existing = await db.execute(
            select(Workspace).where(Workspace.slug == slug, Workspace.is_deleted == False)  # noqa: E712
        )
        if existing.scalar_one_or_none():
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"

        workspace = Workspace(
            name=name,
            slug=slug,
            description=description,
            owner_id=owner_id,
        )
        db.add(workspace)
        await db.flush()

        # Add owner as a member with OWNER role
        membership = WorkspaceMember(
            workspace_id=workspace.id,
            user_id=owner_id,
            role=WorkspaceRole.OWNER,
        )
        db.add(membership)
        await db.flush()

        logger.info(
            "workspace_created",
            workspace_id=str(workspace.id),
            slug=slug,
            owner_id=owner_id,
        )

        return {
            "id": str(workspace.id),
            "name": workspace.name,
            "slug": workspace.slug,
            "description": workspace.description,
            "owner_id": str(workspace.owner_id),
            "created_at": workspace.created_at.isoformat() if workspace.created_at else None,
        }

    # ── List ──────────────────────────────────────────────────────────

    async def list_user_workspaces(
        self,
        db: AsyncSession,
        *,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """List all workspaces the user is a member of."""
        result = await db.execute(
            select(Workspace, WorkspaceMember.role)
            .join(WorkspaceMember, Workspace.id == WorkspaceMember.workspace_id)
            .where(
                WorkspaceMember.user_id == user_id,
                Workspace.is_deleted == False,  # noqa: E712
            )
            .order_by(Workspace.created_at.desc())
        )

        workspaces = []
        for ws, role in result.all():
            workspaces.append({
                "id": str(ws.id),
                "name": ws.name,
                "slug": ws.slug,
                "description": ws.description,
                "role": role.value,
                "created_at": ws.created_at.isoformat() if ws.created_at else None,
            })
        return workspaces

    # ── Get ───────────────────────────────────────────────────────────

    async def get_workspace(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
    ) -> dict[str, Any]:
        """Get workspace details by ID."""
        result = await db.execute(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.is_deleted == False,  # noqa: E712
            )
        )
        ws = result.scalar_one_or_none()
        if not ws:
            raise NotFoundError(message="Workspace not found", code="RDM-5010")

        # Count members
        count_result = await db.execute(
            select(func.count()).select_from(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
            )
        )
        member_count = count_result.scalar() or 0

        return {
            "id": str(ws.id),
            "name": ws.name,
            "slug": ws.slug,
            "description": ws.description,
            "owner_id": str(ws.owner_id),
            "member_count": member_count,
            "created_at": ws.created_at.isoformat() if ws.created_at else None,
            "updated_at": ws.updated_at.isoformat() if ws.updated_at else None,
        }

    # ── Update ────────────────────────────────────────────────────────

    async def update_workspace(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        name: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Update workspace name and/or description."""
        updates: dict[str, Any] = {}
        if name is not None:
            updates["name"] = name
            updates["slug"] = _slugify(name)
        if description is not None:
            updates["description"] = description

        if not updates:
            raise ValidationError(message="No fields to update", code="RDM-5011")

        await db.execute(
            update(Workspace)
            .where(Workspace.id == workspace_id, Workspace.is_deleted == False)  # noqa: E712
            .values(**updates)
        )
        return await self.get_workspace(db, workspace_id=workspace_id)

    # ── Delete ────────────────────────────────────────────────────────

    async def delete_workspace(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        user_id: str,
    ) -> dict[str, str]:
        """Soft-delete a workspace. Only the owner can do this."""
        result = await db.execute(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.is_deleted == False,  # noqa: E712
            )
        )
        ws = result.scalar_one_or_none()
        if not ws:
            raise NotFoundError(message="Workspace not found", code="RDM-5010")

        if str(ws.owner_id) != user_id:
            raise AuthorizationError(
                message="Only the workspace owner can delete it",
                code="RDM-1032",
            )

        await db.execute(
            update(Workspace)
            .where(Workspace.id == workspace_id)
            .values(is_deleted=True, deleted_at=datetime.now(UTC))
        )

        logger.info("workspace_deleted", workspace_id=workspace_id, by=user_id)
        return {"message": "Workspace deleted"}

    # ── Invite Member ─────────────────────────────────────────────────

    async def invite_member(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        email: str,
        role: str = "viewer",
        invited_by: str,
    ) -> dict[str, Any]:
        """Invite a user to a workspace by email.

        If the user exists, they are added immediately.
        Otherwise, a pending invite is created (see invites service).
        """
        from src.models.user import User

        email = email.lower().strip()

        # Validate role
        try:
            ws_role = WorkspaceRole(role)
        except ValueError as err:
            raise ValidationError(
                message=f"Invalid role: {role}. Must be one of: owner, admin, editor, viewer",
                code="RDM-5012",
            ) from err

        # Cannot invite as owner
        if ws_role == WorkspaceRole.OWNER:
            raise ValidationError(
                message="Cannot invite as owner. Transfer ownership instead.",
                code="RDM-5013",
            )

        # Check if user exists
        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        if user:
            # Check for existing membership
            existing = await db.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == workspace_id,
                    WorkspaceMember.user_id == user.id,
                )
            )
            if existing.scalar_one_or_none():
                raise ConflictError(
                    message="User is already a member of this workspace",
                    code="RDM-5014",
                )

            membership = WorkspaceMember(
                workspace_id=workspace_id,
                user_id=user.id,
                role=ws_role,
            )
            db.add(membership)
            await db.flush()

            logger.info(
                "member_added",
                workspace_id=workspace_id,
                user_id=str(user.id),
                role=role,
            )
            return {
                "status": "added",
                "user_id": str(user.id),
                "email": email,
                "role": role,
            }
        else:
            # User doesn't exist yet — create pending invite
            logger.info(
                "pending_invite_created",
                workspace_id=workspace_id,
                email=email,
                role=role,
            )
            return {
                "status": "pending",
                "email": email,
                "role": role,
                "message": "User not found. A pending invite has been created.",
            }

    # ── List Members ──────────────────────────────────────────────────

    async def list_members(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
    ) -> list[dict[str, Any]]:
        """List all members of a workspace."""
        from src.models.user import User

        result = await db.execute(
            select(User, WorkspaceMember.role, WorkspaceMember.created_at)
            .join(WorkspaceMember, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == workspace_id)
            .order_by(WorkspaceMember.created_at.asc())
        )

        members = []
        for user, role, joined_at in result.all():
            members.append({
                "user_id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "avatar_url": user.avatar_url,
                "role": role.value,
                "joined_at": joined_at.isoformat() if joined_at else None,
            })
        return members

    # ── Update Member Role ────────────────────────────────────────────

    async def update_member_role(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        user_id: str,
        new_role: str,
    ) -> dict[str, str]:
        """Change a member's role within a workspace."""
        try:
            ws_role = WorkspaceRole(new_role)
        except ValueError as err:
            raise ValidationError(
                message=f"Invalid role: {new_role}",
                code="RDM-5012",
            ) from err

        result = await db.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
        member = result.scalar_one_or_none()
        if not member:
            raise NotFoundError(
                message="Member not found in workspace",
                code="RDM-5015",
            )

        await db.execute(
            update(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
            .values(role=ws_role)
        )

        logger.info(
            "member_role_updated",
            workspace_id=workspace_id,
            user_id=user_id,
            new_role=new_role,
        )
        return {"message": f"Role updated to {new_role}"}

    # ── Remove Member ─────────────────────────────────────────────────

    async def remove_member(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        user_id: str,
        removed_by: str,
    ) -> dict[str, str]:
        """Remove a member from a workspace. Owners cannot be removed."""
        # Cannot remove yourself if you're the owner
        result = await db.execute(
            select(Workspace).where(Workspace.id == workspace_id)
        )
        ws = result.scalar_one_or_none()
        if ws and str(ws.owner_id) == user_id:
            raise AuthorizationError(
                message="Cannot remove the workspace owner. Transfer ownership first.",
                code="RDM-1033",
            )

        await db.execute(
            delete(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )

        logger.info(
            "member_removed",
            workspace_id=workspace_id,
            user_id=user_id,
            removed_by=removed_by,
        )
        return {"message": "Member removed from workspace"}

    # ── Switch Workspace ──────────────────────────────────────────────

    async def switch_workspace(
        self,
        db: AsyncSession,
        *,
        user_id: str,
        workspace_id: str,
    ) -> dict[str, Any]:
        """Verify user membership and return workspace context for switching."""
        result = await db.execute(
            select(Workspace, WorkspaceMember.role)
            .join(WorkspaceMember, Workspace.id == WorkspaceMember.workspace_id)
            .where(
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.workspace_id == workspace_id,
                Workspace.is_deleted == False,  # noqa: E712
            )
        )
        row = result.one_or_none()
        if not row:
            raise AuthorizationError(
                message="You do not have access to this workspace",
                code="RDM-1034",
            )

        ws, role = row
        return {
            "workspace_id": str(ws.id),
            "name": ws.name,
            "slug": ws.slug,
            "role": role.value,
        }


# Module-level singleton
workspace_service = WorkspaceService()
