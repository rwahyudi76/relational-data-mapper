"""OAuth2 social login service — Google and GitHub.

Provides:
    - Google OAuth2 login (reuses existing google_auth for token exchange)
    - GitHub OAuth2 login
    - Auto-link accounts by email
    - Create profile from social provider data
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.errors.base import AuthenticationError, ExternalServiceError
from src.services.auth import create_access_token, create_refresh_token

logger = structlog.get_logger(__name__)

# GitHub OAuth endpoints
GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_EMAILS_URL = "https://api.github.com/user/emails"

# Google endpoints (reuse from google_auth module)
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"


class SocialAuthService:
    """Handles OAuth2 social login flows for Google and GitHub."""

    def __init__(self) -> None:
        self._settings = get_settings()

    # ------------------------------------------------------------------
    # Google OAuth2 Login
    # ------------------------------------------------------------------

    async def google_login(
        self,
        db: AsyncSession,
        *,
        code: str,
        redirect_uri: str,
    ) -> dict[str, Any]:
        """Exchange Google auth code for tokens and upsert user.

        Returns access_token, refresh_token, and user info.
        """
        # Exchange code for Google tokens
        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": self._settings.GOOGLE_CLIENT_ID,
                    "client_secret": self._settings.GOOGLE_CLIENT_SECRET,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                raise ExternalServiceError(
                    message="Google token exchange failed",
                    code="RDM-7010",
                )
            tokens = token_resp.json()

            # Fetch user info
            user_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            if user_resp.status_code != 200:
                raise ExternalServiceError(
                    message="Failed to fetch Google user info",
                    code="RDM-7011",
                )
            google_user = user_resp.json()

        email = google_user.get("email", "").lower()
        google_id = google_user.get("id")
        full_name = google_user.get("name", email.split("@")[0])
        avatar_url = google_user.get("picture")

        if not email:
            raise AuthenticationError(
                message="Google account has no email",
                code="RDM-1060",
            )

        user_data = await self._upsert_social_user(
            db,
            email=email,
            full_name=full_name,
            avatar_url=avatar_url,
            provider="google",
            provider_id=google_id,
        )

        return self._build_auth_response(user_data)

    # ------------------------------------------------------------------
    # GitHub OAuth2 Login
    # ------------------------------------------------------------------

    async def github_login(
        self,
        db: AsyncSession,
        *,
        code: str,
        redirect_uri: str,
    ) -> dict[str, Any]:
        """Exchange GitHub auth code for tokens and upsert user."""
        github_client_id = getattr(self._settings, "GITHUB_CLIENT_ID", "")
        github_client_secret = getattr(self._settings, "GITHUB_CLIENT_SECRET", "")

        if not github_client_id:
            raise ExternalServiceError(
                message="GitHub OAuth not configured",
                code="RDM-7020",
            )

        async with httpx.AsyncClient(timeout=15.0) as client:
            # Exchange code for access token
            token_resp = await client.post(
                GITHUB_TOKEN_URL,
                headers={"Accept": "application/json"},
                data={
                    "client_id": github_client_id,
                    "client_secret": github_client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            if token_resp.status_code != 200:
                raise ExternalServiceError(
                    message="GitHub token exchange failed",
                    code="RDM-7021",
                )
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise ExternalServiceError(
                    message=f"GitHub OAuth error: {token_data.get('error_description', 'unknown')}",
                    code="RDM-7022",
                )

            # Fetch user profile
            user_resp = await client.get(
                GITHUB_USER_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            github_user = user_resp.json() if user_resp.status_code == 200 else {}

            # Fetch primary email (may be private)
            email = github_user.get("email")
            if not email:
                emails_resp = await client.get(
                    GITHUB_EMAILS_URL,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json",
                    },
                )
                if emails_resp.status_code == 200:
                    for item in emails_resp.json():
                        if item.get("primary") and item.get("verified"):
                            email = item["email"]
                            break

        if not email:
            raise AuthenticationError(
                message="GitHub account has no verified email",
                code="RDM-1061",
            )

        email = email.lower()
        github_id = str(github_user.get("id", ""))
        full_name = github_user.get("name") or github_user.get("login", "")
        avatar_url = github_user.get("avatar_url")

        user_data = await self._upsert_social_user(
            db,
            email=email,
            full_name=full_name,
            avatar_url=avatar_url,
            provider="github",
            provider_id=github_id,
        )

        return self._build_auth_response(user_data)

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    async def _upsert_social_user(
        self,
        db: AsyncSession,
        *,
        email: str,
        full_name: str,
        avatar_url: str | None,
        provider: str,
        provider_id: str | None,
    ) -> dict[str, Any]:
        """Find existing user by email (auto-link) or create a new one."""
        from src.models.user import User

        # Try to find by email
        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        if user:
            # Auto-link: update provider ID and avatar if missing
            updates: dict[str, Any] = {"is_active": True}
            if provider == "google" and not user.google_id and provider_id:
                updates["google_id"] = provider_id
            if not user.avatar_url and avatar_url:
                updates["avatar_url"] = avatar_url

            if updates:
                await db.execute(
                    update(User).where(User.id == user.id).values(**updates)
                )
                await db.flush()

            logger.info(
                "social_login_linked",
                user_id=str(user.id),
                provider=provider,
            )
        else:
            # Create new user (auto-verified since social provider confirmed email)
            user_kwargs: dict[str, Any] = {
                "email": email,
                "full_name": full_name,
                "avatar_url": avatar_url,
                "is_active": True,
            }
            if provider == "google":
                user_kwargs["google_id"] = provider_id

            user = User(**user_kwargs)
            db.add(user)
            await db.flush()

            logger.info(
                "social_login_created",
                user_id=str(user.id),
                provider=provider,
            )

        return {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "avatar_url": user.avatar_url,
            "is_superuser": user.is_superuser,
        }

    @staticmethod
    def _build_auth_response(user_data: dict[str, Any]) -> dict[str, Any]:
        """Build JWT tokens + user response from user data."""
        settings = get_settings()
        extra_claims = {
            "email": user_data["email"],
            "full_name": user_data["full_name"],
            "is_superuser": user_data.get("is_superuser", False),
        }
        access_token = create_access_token(user_data["id"], extra_claims=extra_claims)
        refresh_token = create_refresh_token(user_data["id"])

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": (settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES or 15) * 60,
            "user": user_data,
        }


# Module-level singleton
social_auth_service = SocialAuthService()
