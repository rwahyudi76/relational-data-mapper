"""Auth routes — register, login, refresh, password reset, verify, social login.

Endpoints:
    POST   /api/v1/auth/register         — Register with email + password
    POST   /api/v1/auth/login            — Login, return JWT tokens
    POST   /api/v1/auth/refresh          — Rotate refresh token
    POST   /api/v1/auth/forgot-password  — Request password reset
    POST   /api/v1/auth/reset-password   — Reset password with token
    POST   /api/v1/auth/verify-email     — Verify email address
    GET    /api/v1/auth/me               — Get current user
    POST   /api/v1/auth/social/google    — Google OAuth2 login
    POST   /api/v1/auth/social/github    — GitHub OAuth2 login
    POST   /api/v1/auth/saml/callback    — SAML SSO callback
    POST   /api/v1/auth/totp/setup       — Initialize TOTP 2FA
    POST   /api/v1/auth/totp/verify      — Verify and enable TOTP
    POST   /api/v1/auth/totp/disable     — Disable TOTP 2FA
    GET    /api/v1/auth/sessions         — List active sessions
    DELETE /api/v1/auth/sessions/{id}    — Terminate a session
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field

from src.db.session import get_session

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


# ── Request / Response Schemas ────────────────────────────────────────────


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=255)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    totp_code: str | None = Field(None, description="TOTP code if 2FA is enabled")


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str


class SocialLoginRequest(BaseModel):
    code: str = Field(..., description="OAuth authorization code")
    redirect_uri: str


class SAMLCallbackRequest(BaseModel):
    saml_response: str = Field(..., description="Base64-encoded SAML response")
    workspace_id: str | None = None


class TOTPSetupResponse(BaseModel):
    secret: str
    qr_uri: str
    recovery_codes: list[str]
    message: str


class TOTPVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: dict[str, Any] | None = None


class MessageResponse(BaseModel):
    message: str


# ── Register ──────────────────────────────────────────────────────────────


@router.post("/register", response_model=dict[str, Any], status_code=201)
async def register(
    body: RegisterRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Register a new user account."""
    from src.services.auth import auth_service
    from src.services.password_policy import password_policy_service

    # Validate password against policy
    password_policy_service.validate_or_raise(body.password)

    result = await auth_service.register(
        db,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
    )

    # Store email verification token in Redis
    try:
        from src.cache.redis import get_redis

        redis = await get_redis()
        await redis.setex(
            f"rdm:email_verify:{result['verification_token']}",
            86400,  # 24 hours
            result["user_id"],
        )
    except Exception as exc:
        logger.error("email_verify_token_store_failed", error=str(exc))

    return {
        "message": "Registration successful. Please verify your email.",
        "user_id": result["user_id"],
        "email": result["email"],
    }


# ── Login ─────────────────────────────────────────────────────────────────


@router.post("/login", response_model=AuthResponse)
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Authenticate with email + password."""
    from src.services.auth import auth_service
    from src.services.password_policy import password_policy_service
    from src.services.sessions import session_service
    from src.services.totp import totp_service

    # Check account lockout
    if await password_policy_service.is_locked(user_id=body.email):
        from src.errors.base import AuthenticationError

        raise AuthenticationError(
            message="Account is temporarily locked due to too many failed attempts",
            code="RDM-1091",
        )

    try:
        result = await auth_service.login(db, email=body.email, password=body.password)
    except Exception:
        # Record failed attempt
        with contextlib.suppress(Exception):
            await password_policy_service.record_failed_attempt(user_id=body.email)
        raise

    # Clear failed attempts on success
    await password_policy_service.clear_failed_attempts(user_id=body.email)

    # Check 2FA
    user_id = result["user"]["id"]
    if await totp_service.is_enabled(user_id=user_id):
        if not body.totp_code:
            from src.errors.base import AuthenticationError

            raise AuthenticationError(
                message="Two-factor authentication code required",
                code="RDM-1075",
                detail={"requires_2fa": True},
            )
        if not await totp_service.verify_code(user_id=user_id, code=body.totp_code):
            from src.errors.base import AuthenticationError

            raise AuthenticationError(
                message="Invalid two-factor authentication code",
                code="RDM-1076",
            )

    # Create session record
    try:
        ip = request.client.host if request.client else None
        ua = request.headers.get("User-Agent")
        await session_service.create_session(
            user_id=user_id,
            ip_address=ip,
            user_agent=ua,
        )
    except Exception as exc:
        logger.warning("session_create_failed", error=str(exc))

    return result


# ── Refresh ───────────────────────────────────────────────────────────────


@router.post("/refresh", response_model=AuthResponse)
async def refresh_tokens(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Exchange a refresh token for new access + refresh tokens."""
    from src.services.auth import auth_service

    return await auth_service.refresh_tokens(db, refresh_token=body.refresh_token)


# ── Forgot Password ──────────────────────────────────────────────────────


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    body: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Request a password reset email."""
    from src.services.auth import auth_service

    result = await auth_service.forgot_password(db, email=body.email)
    return {"message": result["message"]}


# ── Reset Password ───────────────────────────────────────────────────────


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    body: ResetPasswordRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Reset password using a valid reset token."""
    from src.services.auth import auth_service
    from src.services.password_policy import password_policy_service

    password_policy_service.validate_or_raise(body.new_password)
    return await auth_service.reset_password(
        db, token=body.token, new_password=body.new_password
    )


# ── Verify Email ─────────────────────────────────────────────────────────


@router.post("/verify-email", response_model=MessageResponse)
async def verify_email(
    body: VerifyEmailRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Verify email address with the token from registration."""
    from src.services.auth import auth_service

    return await auth_service.verify_email(db, token=body.token)


# ── Get Current User ─────────────────────────────────────────────────────


@router.get("/me")
async def get_me(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Get the current authenticated user's profile."""
    from src.services.auth import auth_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await auth_service.get_current_user(db, user_id=user_id)


# ── Social Login — Google ────────────────────────────────────────────────


@router.post("/social/google", response_model=AuthResponse)
async def google_social_login(
    body: SocialLoginRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Login or register via Google OAuth2."""
    from src.services.social_auth import social_auth_service

    return await social_auth_service.google_login(
        db, code=body.code, redirect_uri=body.redirect_uri
    )


# ── Social Login — GitHub ────────────────────────────────────────────────


@router.post("/social/github", response_model=AuthResponse)
async def github_social_login(
    body: SocialLoginRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Login or register via GitHub OAuth2."""
    from src.services.social_auth import social_auth_service

    return await social_auth_service.github_login(
        db, code=body.code, redirect_uri=body.redirect_uri
    )


# ── SAML SSO ─────────────────────────────────────────────────────────────


@router.post("/saml/callback", response_model=AuthResponse)
async def saml_callback(
    body: SAMLCallbackRequest,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Process SAML SSO assertion from Identity Provider."""
    from src.services.saml_auth import saml_auth_service

    return await saml_auth_service.process_saml_response(
        db,
        saml_response_b64=body.saml_response,
        workspace_id=body.workspace_id,
    )


# ── TOTP 2FA ─────────────────────────────────────────────────────────────


@router.post("/totp/setup", response_model=TOTPSetupResponse)
async def totp_setup(
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Generate TOTP secret and QR code URI for 2FA setup."""
    from src.services.totp import totp_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await totp_service.setup_totp(db, user_id=user_id)


@router.post("/totp/verify", response_model=dict[str, Any])
async def totp_verify(
    body: TOTPVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Verify TOTP code to enable 2FA."""
    from src.services.totp import totp_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await totp_service.verify_and_enable(db, user_id=user_id, code=body.code)


@router.post("/totp/disable", response_model=MessageResponse)
async def totp_disable(
    body: TOTPVerifyRequest,
    request: Request,
) -> dict[str, str]:
    """Disable 2FA (requires current TOTP or recovery code)."""
    from src.services.totp import totp_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await totp_service.disable_totp(user_id=user_id, code=body.code)


# ── Sessions ──────────────────────────────────────────────────────────────


@router.get("/sessions")
async def list_sessions(
    request: Request,
) -> list[dict[str, Any]]:
    """List all active sessions for the current user."""
    from src.services.sessions import session_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await session_service.list_sessions(user_id=user_id)


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def terminate_session(
    session_id: str,
    request: Request,
) -> dict[str, str]:
    """Terminate a specific session (force logout)."""
    from src.services.sessions import session_service

    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        from src.errors.base import AuthenticationError

        raise AuthenticationError(message="Not authenticated", code="RDM-1001")

    return await session_service.destroy_session(user_id=user_id, session_id=session_id)
