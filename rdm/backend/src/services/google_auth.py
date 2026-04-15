"""Google OAuth2 connection flow.

Handles OAuth2 authorization URL generation, token exchange,
encrypted refresh token storage, and automatic token refresh.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import httpx
import structlog
from cryptography.fernet import Fernet
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.errors import AuthenticationError, ConnectionError, ExternalServiceError

logger = structlog.get_logger(__name__)

# Google OAuth2 endpoints
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"

# Scopes required for Google Sheets access
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]


def _derive_fernet_key(secret_key: str) -> bytes:
    """Derive a Fernet-compatible key from the application SECRET_KEY."""
    key_bytes = hashlib.sha256(secret_key.encode()).digest()
    return base64.urlsafe_b64encode(key_bytes)


def encrypt_token(token: str) -> str:
    """Encrypt a token using Fernet with the app SECRET_KEY."""
    settings = get_settings()
    fernet = Fernet(_derive_fernet_key(settings.SECRET_KEY))
    return fernet.encrypt(token.encode()).decode()


def decrypt_token(encrypted_token: str) -> str:
    """Decrypt a token using Fernet with the app SECRET_KEY."""
    settings = get_settings()
    fernet = Fernet(_derive_fernet_key(settings.SECRET_KEY))
    try:
        return fernet.decrypt(encrypted_token.encode()).decode()
    except Exception as exc:
        logger.error("token_decrypt_failed", error=str(exc))
        raise AuthenticationError(
            message="Failed to decrypt stored credentials",
            error_code="RDM-1010",
        ) from exc


class GoogleOAuthService:
    """Manages Google OAuth2 connection lifecycle."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._client_id = self._settings.GOOGLE_CLIENT_ID
        self._client_secret = self._settings.GOOGLE_CLIENT_SECRET

    def generate_auth_url(
        self,
        redirect_uri: str,
        user_id: UUID,
        workspace_id: UUID,
    ) -> dict[str, str]:
        """Generate Google OAuth2 authorization URL with CSRF state.

        Returns:
            Dict with 'auth_url' and 'state' (for CSRF verification).
        """
        if not self._client_id:
            raise ConnectionError(
                message="Google OAuth2 not configured — GOOGLE_CLIENT_ID missing",
                error_code="RDM-2010",
            )

        state = secrets.token_urlsafe(32)

        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(GOOGLE_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "include_granted_scopes": "true",
        }

        query_string = "&".join(f"{k}={httpx.QueryParams({k: v})}" for k, v in params.items())
        # Build URL properly
        auth_url = f"{GOOGLE_AUTH_URL}?{httpx.QueryParams(params)}"

        logger.info(
            "google_auth_url_generated",
            user_id=str(user_id),
            workspace_id=str(workspace_id),
        )

        return {"auth_url": auth_url, "state": state}

    async def exchange_code_for_tokens(
        self,
        code: str,
        redirect_uri: str,
    ) -> dict[str, Any]:
        """Exchange authorization code for access + refresh tokens.

        Returns:
            Dict with access_token, refresh_token, expires_at, user_info.
        """
        async with httpx.AsyncClient(timeout=15.0) as client:
            # Exchange code for tokens
            token_response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )

            if token_response.status_code != 200:
                error_data = token_response.json()
                logger.error(
                    "google_token_exchange_failed",
                    status=token_response.status_code,
                    error=error_data.get("error"),
                )
                raise ExternalServiceError(
                    message=f"Google token exchange failed: {error_data.get('error_description', 'Unknown error')}",
                    error_code="RDM-7010",
                )

            tokens = token_response.json()

            # Get user info for the connected account
            user_info_response = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )

            user_info = (
                user_info_response.json()
                if user_info_response.status_code == 200
                else {}
            )

        expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=tokens.get("expires_in", 3600)
        )

        return {
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token"),
            "expires_at": expires_at,
            "token_type": tokens.get("token_type", "Bearer"),
            "scope": tokens.get("scope", ""),
            "user_info": {
                "email": user_info.get("email"),
                "name": user_info.get("name"),
                "picture": user_info.get("picture"),
                "google_id": user_info.get("id"),
            },
        }

    async def refresh_access_token(
        self,
        encrypted_refresh_token: str,
    ) -> dict[str, Any]:
        """Use stored refresh token to obtain a new access token.

        Returns:
            Dict with new access_token and expires_at.
        """
        refresh_token = decrypt_token(encrypted_refresh_token)

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )

            if response.status_code != 200:
                error_data = response.json()
                logger.error(
                    "google_token_refresh_failed",
                    status=response.status_code,
                    error=error_data.get("error"),
                )
                raise AuthenticationError(
                    message="Google token refresh failed — re-authorization required",
                    error_code="RDM-1011",
                )

            tokens = response.json()

        expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=tokens.get("expires_in", 3600)
        )

        logger.info("google_token_refreshed")

        return {
            "access_token": tokens["access_token"],
            "expires_at": expires_at,
        }

    async def revoke_token(self, encrypted_refresh_token: str) -> bool:
        """Revoke a stored Google refresh token."""
        refresh_token = decrypt_token(encrypted_refresh_token)

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                GOOGLE_REVOKE_URL,
                params={"token": refresh_token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

        revoked = response.status_code == 200
        logger.info("google_token_revoked", success=revoked)
        return revoked

    async def get_valid_access_token(
        self,
        encrypted_refresh_token: str,
        encrypted_access_token: str | None,
        token_expires_at: datetime | None,
    ) -> str:
        """Return a valid access token, refreshing if expired.

        This is the main entry point for any service that needs
        to make Google API calls on behalf of the user.
        """
        # Check if current access token is still valid (with 5-min buffer)
        if (
            encrypted_access_token
            and token_expires_at
            and token_expires_at > datetime.now(timezone.utc) + timedelta(minutes=5)
        ):
            return decrypt_token(encrypted_access_token)

        # Refresh the token
        result = await self.refresh_access_token(encrypted_refresh_token)
        return result["access_token"]


# Module-level singleton
google_oauth_service = GoogleOAuthService()
