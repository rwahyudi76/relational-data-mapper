"""Authentication service — registration, login, token management, password reset.

Provides:
    - Email + password registration (bcrypt cost 12)
    - Login with access token (15 min) + refresh token (7 days)
    - Refresh token rotation
    - Password reset flow (token-based)
    - Email verification
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.errors.base import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

logger = structlog.get_logger(__name__)

# Bcrypt with explicit cost factor 12
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------

def _build_jwt_secret() -> str:
    """Return the JWT signing key, falling back to app SECRET_KEY."""
    settings = get_settings()
    return settings.JWT_SECRET_KEY or settings.SECRET_KEY


def create_access_token(
    subject: str,
    *,
    extra_claims: dict[str, Any] | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Create a short-lived access JWT (default 15 min)."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES or 15,
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
        "jti": uuid.uuid4().hex,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, _build_jwt_secret(), algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(
    subject: str,
    *,
    expires_days: int | None = None,
) -> str:
    """Create a long-lived refresh JWT (default 7 days)."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(
        days=expires_days or settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS or 7,
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "refresh",
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _build_jwt_secret(), algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT. Raises AuthenticationError on failure."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            _build_jwt_secret(),
            algorithms=[settings.JWT_ALGORITHM],
        )
        return payload
    except JWTError as exc:
        raise AuthenticationError(
            message=f"Invalid or expired token: {exc}",
            code="RDM-1005",
        ) from exc


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


# ---------------------------------------------------------------------------
# Auth Service
# ---------------------------------------------------------------------------

class AuthService:
    """Core authentication operations backed by SQLAlchemy async sessions."""

    # ── Register ──────────────────────────────────────────────────────

    async def register(
        self,
        db: AsyncSession,
        *,
        email: str,
        password: str,
        full_name: str,
    ) -> dict[str, Any]:
        """Register a new user with email + password.

        Returns dict with user data and email verification token.
        """
        from src.models.user import User

        email = email.lower().strip()

        # Check duplicate
        existing = await db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none():
            raise ConflictError(
                message="An account with this email already exists",
                code="RDM-1020",
            )

        # Validate password strength (delegate to password_policy if available)
        if len(password) < 8:
            raise ValidationError(
                message="Password must be at least 8 characters",
                code="RDM-1021",
            )

        hashed = hash_password(password)
        verification_token = secrets.token_urlsafe(48)

        user = User(
            email=email,
            full_name=full_name,
            password_hash=hashed,
            is_active=False,  # Require email verification
        )
        db.add(user)
        await db.flush()

        logger.info("user_registered", user_id=str(user.id), email=email)

        return {
            "user_id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "verification_token": verification_token,
        }

    # ── Login ─────────────────────────────────────────────────────────

    async def login(
        self,
        db: AsyncSession,
        *,
        email: str,
        password: str,
    ) -> dict[str, Any]:
        """Authenticate user with email + password.

        Returns access_token, refresh_token, and user info.
        """
        from src.models.user import User

        email = email.lower().strip()

        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        if not user or not user.password_hash:
            raise AuthenticationError(
                message="Invalid email or password",
                code="RDM-1010",
            )

        if not verify_password(password, user.password_hash):
            logger.warning("login_failed_bad_password", email=email)
            raise AuthenticationError(
                message="Invalid email or password",
                code="RDM-1010",
            )

        if not user.is_active:
            raise AuthenticationError(
                message="Account is not active. Please verify your email.",
                code="RDM-1011",
            )

        # Build tokens
        extra_claims = {
            "email": user.email,
            "full_name": user.full_name,
            "is_superuser": user.is_superuser,
        }
        access_token = create_access_token(str(user.id), extra_claims=extra_claims)
        refresh_token = create_refresh_token(str(user.id))

        logger.info("user_logged_in", user_id=str(user.id))

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": (get_settings().JWT_ACCESS_TOKEN_EXPIRE_MINUTES or 15) * 60,
            "user": {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "avatar_url": user.avatar_url,
                "is_superuser": user.is_superuser,
            },
        }

    # ── Refresh ───────────────────────────────────────────────────────

    async def refresh_tokens(
        self,
        db: AsyncSession,
        *,
        refresh_token: str,
    ) -> dict[str, Any]:
        """Rotate refresh token: validate old, issue new pair.

        The old refresh token is implicitly invalidated by JTI tracking
        (store revoked JTIs in Redis for the token's remaining TTL).
        """
        from src.models.user import User

        payload = decode_token(refresh_token)

        if payload.get("type") != "refresh":
            raise AuthenticationError(
                message="Invalid token type — expected refresh token",
                code="RDM-1012",
            )

        user_id = payload.get("sub")
        old_jti = payload.get("jti")

        # Revoke old refresh token in Redis (best-effort)
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            ttl = max(0, int(payload["exp"] - datetime.now(timezone.utc).timestamp()))
            if old_jti and ttl > 0:
                await redis.setex(f"rdm:revoked_jti:{old_jti}", ttl, "1")
        except Exception as exc:
            logger.warning("jti_revocation_failed", error=str(exc))

        # Verify user still exists and is active
        result = await db.execute(
            select(User).where(User.id == user_id, User.is_active == True)  # noqa: E712
        )
        user = result.scalar_one_or_none()
        if not user:
            raise AuthenticationError(
                message="User not found or inactive",
                code="RDM-1013",
            )

        extra_claims = {
            "email": user.email,
            "full_name": user.full_name,
            "is_superuser": user.is_superuser,
        }
        new_access = create_access_token(str(user.id), extra_claims=extra_claims)
        new_refresh = create_refresh_token(str(user.id))

        logger.info("tokens_refreshed", user_id=str(user.id))

        return {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_type": "bearer",
            "expires_in": (get_settings().JWT_ACCESS_TOKEN_EXPIRE_MINUTES or 15) * 60,
        }

    # ── Forgot Password ──────────────────────────────────────────────

    async def forgot_password(
        self,
        db: AsyncSession,
        *,
        email: str,
    ) -> dict[str, Any]:
        """Generate a password reset token (valid 1 hour).

        Always returns success to prevent email enumeration.
        """
        from src.models.user import User

        email = email.lower().strip()
        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        reset_token = secrets.token_urlsafe(48)

        if user:
            # Store token in Redis with 1-hour TTL
            try:
                from src.cache.redis import get_redis

                redis = await get_redis()
                await redis.setex(
                    f"rdm:password_reset:{reset_token}",
                    3600,
                    str(user.id),
                )
            except Exception as exc:
                logger.error("password_reset_token_store_failed", error=str(exc))
                raise

            logger.info("password_reset_requested", user_id=str(user.id))
        else:
            logger.info("password_reset_no_user", email=email)

        return {
            "message": "If an account with that email exists, a reset link has been sent.",
            "reset_token": reset_token if user else None,  # Only for dev/testing
        }

    # ── Reset Password ────────────────────────────────────────────────

    async def reset_password(
        self,
        db: AsyncSession,
        *,
        token: str,
        new_password: str,
    ) -> dict[str, str]:
        """Reset password using a valid reset token."""
        from src.models.user import User

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            user_id = await redis.get(f"rdm:password_reset:{token}")
        except Exception as exc:
            raise AuthenticationError(
                message="Password reset service unavailable",
                code="RDM-1014",
            ) from exc

        if not user_id:
            raise AuthenticationError(
                message="Invalid or expired reset token",
                code="RDM-1015",
            )

        if len(new_password) < 8:
            raise ValidationError(
                message="Password must be at least 8 characters",
                code="RDM-1021",
            )

        hashed = hash_password(new_password)
        await db.execute(
            update(User).where(User.id == user_id).values(password_hash=hashed)
        )

        # Invalidate the reset token
        try:
            await redis.delete(f"rdm:password_reset:{token}")
        except Exception:
            pass

        logger.info("password_reset_completed", user_id=user_id)
        return {"message": "Password has been reset successfully"}

    # ── Verify Email ──────────────────────────────────────────────────

    async def verify_email(
        self,
        db: AsyncSession,
        *,
        token: str,
    ) -> dict[str, str]:
        """Verify user email with the token sent during registration."""
        from src.models.user import User

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            user_id = await redis.get(f"rdm:email_verify:{token}")
        except Exception as exc:
            raise AuthenticationError(
                message="Email verification service unavailable",
                code="RDM-1016",
            ) from exc

        if not user_id:
            raise AuthenticationError(
                message="Invalid or expired verification token",
                code="RDM-1017",
            )

        await db.execute(
            update(User).where(User.id == user_id).values(is_active=True)
        )

        # Clean up
        try:
            await redis.delete(f"rdm:email_verify:{token}")
        except Exception:
            pass

        logger.info("email_verified", user_id=user_id)
        return {"message": "Email verified successfully. You can now log in."}

    # ── Get Current User ──────────────────────────────────────────────

    async def get_current_user(
        self,
        db: AsyncSession,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        """Retrieve current user profile from token subject."""
        from src.models.user import User

        result = await db.execute(
            select(User).where(User.id == user_id, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError(message="User not found", code="RDM-1018")

        return {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "avatar_url": user.avatar_url,
            "is_active": user.is_active,
            "is_superuser": user.is_superuser,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        }


# Module-level singleton
auth_service = AuthService()
