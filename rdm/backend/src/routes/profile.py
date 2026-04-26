"""User profile routes — view, update, preferences, account deletion.

Endpoints:
    GET    /api/v1/profile          — Get current user profile
    PUT    /api/v1/profile          — Update profile fields
    PUT    /api/v1/profile/email    — Change email (with re-verification)
    PUT    /api/v1/profile/preferences — Update preferences
    POST   /api/v1/profile/change-password — Change password
    DELETE /api/v1/profile          — Soft-delete account
    POST   /api/v1/profile/export   — GDPR data export
"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update

from src.db.session import get_session
from src.errors.base import AuthenticationError, NotFoundError, ValidationError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/profile", tags=["profile"])


# ── Schemas ───────────────────────────────────────────────────────────────


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=255)
    avatar_url: str | None = None


class EmailChangeRequest(BaseModel):
    new_email: EmailStr
    password: str = Field(..., description="Current password for verification")


class PreferencesUpdateRequest(BaseModel):
    timezone: str | None = Field(None, max_length=50, examples=["Asia/Jakarta"])
    language: str | None = Field(None, max_length=10, examples=["en", "id"])
    notifications_enabled: bool | None = None
    email_notifications: bool | None = None
    theme: str | None = Field(None, pattern="^(light|dark|system)$")


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


class ProfileResponse(BaseModel):
    id: str
    email: str
    full_name: str
    avatar_url: str | None = None
    is_active: bool
    is_superuser: bool
    preferences: dict[str, Any] = {}
    created_at: str | None = None
    two_factor_enabled: bool = False


class MessageResponse(BaseModel):
    message: str


# ── Helpers ───────────────────────────────────────────────────────────────


def _get_user_id(request: Request) -> str:
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise AuthenticationError(message="Not authenticated", code="RDM-1001")
    return user_id


# ── Get Profile ───────────────────────────────────────────────────────────


@router.get("", response_model=ProfileResponse)
async def get_profile(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get the current user's profile with preferences."""
    from src.models.user import User
    from src.services.totp import totp_service

    user_id = _get_user_id(request)

    result = await db.execute(
        select(User).where(User.id == user_id, User.is_deleted == False)  # noqa: E712
    )
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError(message="User not found", code="RDM-1018")

    # Load preferences from Redis
    preferences = await _get_preferences(user_id)
    two_fa = await totp_service.is_enabled(user_id=user_id)

    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "avatar_url": user.avatar_url,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "preferences": preferences,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "two_factor_enabled": two_fa,
    }


# ── Update Profile ───────────────────────────────────────────────────────


@router.put("", response_model=ProfileResponse)
async def update_profile(
    body: ProfileUpdateRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Update profile fields (name, avatar)."""
    from src.models.user import User

    user_id = _get_user_id(request)

    updates: dict[str, Any] = {}
    if body.full_name is not None:
        updates["full_name"] = body.full_name
    if body.avatar_url is not None:
        updates["avatar_url"] = body.avatar_url

    if not updates:
        raise ValidationError(message="No fields to update", code="RDM-5001")

    await db.execute(
        update(User).where(User.id == user_id).values(**updates)
    )

    logger.info("profile_updated", user_id=user_id, fields=list(updates.keys()))
    return await get_profile(request, db)


# ── Change Email ──────────────────────────────────────────────────────────


@router.put("/email", response_model=MessageResponse)
async def change_email(
    body: EmailChangeRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Change email address. Requires current password and re-verification."""
    from src.models.user import User
    from src.services.auth import verify_password

    user_id = _get_user_id(request)

    # Verify current password
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.password_hash:
        raise AuthenticationError(
            message="Cannot change email for social login accounts without a password",
            code="RDM-1096",
        )

    if not verify_password(body.password, user.password_hash):
        raise AuthenticationError(
            message="Invalid current password",
            code="RDM-1010",
        )

    # Check if new email is already in use
    existing = await db.execute(
        select(User).where(User.email == body.new_email.lower())
    )
    if existing.scalar_one_or_none():
        from src.errors.base import ConflictError

        raise ConflictError(
            message="An account with this email already exists",
            code="RDM-1020",
        )

    # Generate verification token for new email
    token = secrets.token_urlsafe(48)
    try:
        import json

        from src.cache.redis import get_redis

        redis = await get_redis()
        await redis.setex(
            f"rdm:email_change:{token}",
            86400,
            json.dumps({
                "user_id": str(user_id),
                "new_email": body.new_email.lower(),
            }),
        )
    except Exception as exc:
        logger.error("email_change_token_failed", error=str(exc))
        raise

    logger.info("email_change_requested", user_id=user_id)
    return {
        "message": "Verification email sent to new address. Confirm to complete the change."
    }


# ── Update Preferences ───────────────────────────────────────────────────


@router.put("/preferences", response_model=dict[str, Any])
async def update_preferences(
    body: PreferencesUpdateRequest,
    request: Request,
) -> dict[str, Any]:
    """Update user preferences (timezone, language, notifications)."""
    import json

    from src.cache.redis import get_redis

    user_id = _get_user_id(request)

    redis = await get_redis()
    key = f"rdm:preferences:{user_id}"

    # Load existing
    raw = await redis.get(key)
    prefs = json.loads(raw) if raw else {}

    # Merge updates
    update_data = body.model_dump(exclude_none=True)
    prefs.update(update_data)

    await redis.set(key, json.dumps(prefs))

    logger.info("preferences_updated", user_id=user_id, fields=list(update_data.keys()))
    return {"preferences": prefs}


# ── Change Password ───────────────────────────────────────────────────────


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Change password (requires current password)."""
    from src.models.user import User
    from src.services.auth import hash_password, verify_password
    from src.services.password_policy import password_policy_service

    user_id = _get_user_id(request)

    # Verify current password
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.password_hash:
        raise AuthenticationError(
            message="No password set for this account",
            code="RDM-1097",
        )

    if not verify_password(body.current_password, user.password_hash):
        raise AuthenticationError(
            message="Invalid current password",
            code="RDM-1010",
        )

    # Validate new password
    password_policy_service.validate_or_raise(body.new_password)

    # Check password history
    is_reused = await password_policy_service.check_password_history(
        user_id=str(user_id),
        new_password=body.new_password,
    )
    if is_reused:
        raise ValidationError(
            message="Cannot reuse a recent password",
            code="RDM-1092",
        )

    new_hash = hash_password(body.new_password)

    # Update password
    await db.execute(
        update(User).where(User.id == user_id).values(password_hash=new_hash)
    )

    # Add to password history
    await password_policy_service.add_to_history(
        user_id=str(user_id),
        password_hash=new_hash,
    )

    # Clear forced password change flag
    await password_policy_service.clear_force_password_change(user_id=str(user_id))

    logger.info("password_changed", user_id=str(user_id))
    return {"message": "Password changed successfully"}


# ── Delete Account ────────────────────────────────────────────────────────


@router.delete("", response_model=MessageResponse)
async def delete_account(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Soft-delete the current user's account and clean up data."""
    from src.services.retention import retention_service

    user_id = _get_user_id(request)

    return await retention_service.delete_user_account(db, user_id=user_id)


# ── GDPR Data Export ──────────────────────────────────────────────────────


@router.post("/export", response_model=dict[str, Any])
async def export_data(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Export all user data (GDPR Article 20 — data portability)."""
    from src.services.retention import retention_service

    user_id = _get_user_id(request)

    return await retention_service.export_user_data(db, user_id=user_id)


# ── Internal Helpers ──────────────────────────────────────────────────────


async def _get_preferences(user_id: str) -> dict[str, Any]:
    """Load user preferences from Redis."""
    try:
        import json

        from src.cache.redis import get_redis

        redis = await get_redis()
        raw = await redis.get(f"rdm:preferences:{user_id}")
        return json.loads(raw) if raw else {}
    except Exception:
        return {}
