"""Invite system service — email invites with magic links.

Provides:
    - Invite by email with magic link token
    - Configurable expiry (default 24h)
    - Bulk invite
    - Pending invite management (list, resend, revoke)
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select

from src.errors.base import ConflictError, NotFoundError, ValidationError
from src.models.workspace import WorkspaceMember, WorkspaceRole

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

INVITE_TTL_SECONDS = 24 * 3600  # 24 hours
INVITE_KEY_PREFIX = "rdm:invite"
WORKSPACE_INVITES_PREFIX = "rdm:workspace_invites"
MAGIC_LINK_TOKEN_LENGTH = 48


class InviteService:
    """Manages workspace invitations stored in Redis."""

    # ── Send Single Invite ────────────────────────────────────────────

    async def create_invite(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        email: str,
        role: str = "viewer",
        invited_by: str,
        expires_hours: int = 24,
    ) -> dict[str, Any]:
        """Create an invite and return the magic link token.

        If the user already exists and is a member, raise ConflictError.
        """
        from src.cache.redis import get_redis
        from src.models.user import User

        email = email.lower().strip()

        # Validate role
        try:
            ws_role = WorkspaceRole(role)
        except ValueError as err:
            raise ValidationError(
                message=f"Invalid role: {role}",
                code="RDM-5040",
            ) from err

        if ws_role == WorkspaceRole.OWNER:
            raise ValidationError(
                message="Cannot invite as owner",
                code="RDM-5041",
            )

        # Check if user is already a member
        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        if user:
            existing = await db.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == workspace_id,
                    WorkspaceMember.user_id == user.id,
                )
            )
            if existing.scalar_one_or_none():
                raise ConflictError(
                    message="User is already a member of this workspace",
                    code="RDM-5042",
                )

        # Generate magic link token
        token = secrets.token_urlsafe(MAGIC_LINK_TOKEN_LENGTH)
        invite_id = uuid.uuid4().hex
        ttl = expires_hours * 3600

        invite_data = {
            "id": invite_id,
            "token": token,
            "workspace_id": workspace_id,
            "email": email,
            "role": role,
            "invited_by": invited_by,
            "created_at": datetime.now(UTC).isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(hours=expires_hours)).isoformat(),
            "status": "pending",
        }

        redis = await get_redis()

        # Store by token for O(1) lookup during acceptance
        await redis.setex(
            f"{INVITE_KEY_PREFIX}:token:{token}",
            ttl,
            json.dumps(invite_data),
        )

        # Store by ID for management
        await redis.setex(
            f"{INVITE_KEY_PREFIX}:{invite_id}",
            ttl,
            json.dumps(invite_data),
        )

        # Add to workspace invite set
        await redis.sadd(f"{WORKSPACE_INVITES_PREFIX}:{workspace_id}", invite_id)
        await redis.expire(f"{WORKSPACE_INVITES_PREFIX}:{workspace_id}", ttl)

        logger.info(
            "invite_created",
            invite_id=invite_id,
            workspace_id=workspace_id,
            email=email,
            role=role,
        )

        return {
            "invite_id": invite_id,
            "token": token,
            "email": email,
            "role": role,
            "expires_at": invite_data["expires_at"],
            "magic_link": f"/api/v1/auth/accept-invite?token={token}",
        }

    # ── Bulk Invite ───────────────────────────────────────────────────

    async def bulk_invite(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        emails: list[str],
        role: str = "viewer",
        invited_by: str,
    ) -> dict[str, Any]:
        """Send invites to multiple emails. Returns results per email."""
        results: list[dict[str, Any]] = []
        succeeded = 0
        failed = 0

        for email in emails:
            try:
                invite = await self.create_invite(
                    db,
                    workspace_id=workspace_id,
                    email=email.strip(),
                    role=role,
                    invited_by=invited_by,
                )
                results.append({
                    "email": email,
                    "status": "sent",
                    "invite_id": invite["invite_id"],
                })
                succeeded += 1
            except (ConflictError, ValidationError) as exc:
                results.append({
                    "email": email,
                    "status": "failed",
                    "error": exc.message,
                })
                failed += 1

        return {
            "total": len(emails),
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
        }

    # ── Accept Invite ─────────────────────────────────────────────────

    async def accept_invite(
        self,
        db: AsyncSession,
        *,
        token: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Accept an invite using the magic link token.

        The user must be authenticated. Their email must match the invite email,
        OR they can accept any invite directed to them.
        """
        from src.cache.redis import get_redis
        from src.models.user import User

        redis = await get_redis()
        raw = await redis.get(f"{INVITE_KEY_PREFIX}:token:{token}")

        if not raw:
            raise NotFoundError(
                message="Invite not found or expired",
                code="RDM-5043",
            )

        invite = json.loads(raw)

        # Verify the accepting user's email matches
        result = await db.execute(
            select(User).where(User.id == user_id, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError(message="User not found", code="RDM-1018")

        if user.email != invite["email"]:
            raise ValidationError(
                message="This invite was sent to a different email address",
                code="RDM-5044",
            )

        # Check not already a member
        existing = await db.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == invite["workspace_id"],
                WorkspaceMember.user_id == user_id,
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError(
                message="You are already a member of this workspace",
                code="RDM-5042",
            )

        # Add to workspace
        ws_role = WorkspaceRole(invite["role"])
        membership = WorkspaceMember(
            workspace_id=invite["workspace_id"],
            user_id=user_id,
            role=ws_role,
        )
        db.add(membership)
        await db.flush()

        # Clean up invite
        invite_id = invite["id"]
        await redis.delete(f"{INVITE_KEY_PREFIX}:token:{token}")
        await redis.delete(f"{INVITE_KEY_PREFIX}:{invite_id}")
        await redis.srem(f"{WORKSPACE_INVITES_PREFIX}:{invite['workspace_id']}", invite_id)

        logger.info(
            "invite_accepted",
            invite_id=invite_id,
            user_id=user_id,
            workspace_id=invite["workspace_id"],
        )

        return {
            "status": "accepted",
            "workspace_id": invite["workspace_id"],
            "role": invite["role"],
        }

    # ── List Pending Invites ──────────────────────────────────────────

    async def list_pending_invites(
        self,
        *,
        workspace_id: str,
    ) -> list[dict[str, Any]]:
        """List all pending invites for a workspace."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        invite_ids = await redis.smembers(f"{WORKSPACE_INVITES_PREFIX}:{workspace_id}")

        invites = []
        expired_ids = []

        for iid in invite_ids:
            raw = await redis.get(f"{INVITE_KEY_PREFIX}:{iid}")
            if raw:
                data = json.loads(raw)
                invites.append({
                    "id": data["id"],
                    "email": data["email"],
                    "role": data["role"],
                    "invited_by": data.get("invited_by"),
                    "created_at": data.get("created_at"),
                    "expires_at": data.get("expires_at"),
                    "status": data.get("status", "pending"),
                })
            else:
                expired_ids.append(iid)

        # Cleanup expired
        if expired_ids:
            await redis.srem(f"{WORKSPACE_INVITES_PREFIX}:{workspace_id}", *expired_ids)

        return invites

    # ── Revoke Invite ─────────────────────────────────────────────────

    async def revoke_invite(
        self,
        *,
        invite_id: str,
        workspace_id: str,
    ) -> dict[str, str]:
        """Revoke a pending invite."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        raw = await redis.get(f"{INVITE_KEY_PREFIX}:{invite_id}")

        if not raw:
            raise NotFoundError(message="Invite not found", code="RDM-5045")

        invite = json.loads(raw)
        if invite.get("workspace_id") != workspace_id:
            raise NotFoundError(message="Invite not found in this workspace", code="RDM-5045")

        # Delete both stores
        token = invite.get("token")
        if token:
            await redis.delete(f"{INVITE_KEY_PREFIX}:token:{token}")
        await redis.delete(f"{INVITE_KEY_PREFIX}:{invite_id}")
        await redis.srem(f"{WORKSPACE_INVITES_PREFIX}:{workspace_id}", invite_id)

        logger.info("invite_revoked", invite_id=invite_id, workspace_id=workspace_id)
        return {"message": "Invite revoked"}


# Module-level singleton
invite_service = InviteService()
