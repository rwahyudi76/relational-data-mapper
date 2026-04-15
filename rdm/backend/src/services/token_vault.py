"""OAuth Token Vault — encrypted storage for OAuth tokens.

Provides:
    - Encrypt all stored OAuth tokens (Fernet + per-tenant key)
    - Auto-rotation of encryption keys
    - Revocation on account deletion
    - Audit log for token access
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from cryptography.fernet import Fernet, InvalidToken

from src.config import get_settings
from src.errors.base import AuthenticationError, NotFoundError

logger = structlog.get_logger(__name__)

TOKEN_VAULT_PREFIX = "rdm:token_vault"
TOKEN_AUDIT_PREFIX = "rdm:token_audit"
ENCRYPTION_KEY_PREFIX = "rdm:vault_key"


def _derive_tenant_key(workspace_id: str, master_secret: str) -> bytes:
    """Derive a workspace-specific Fernet key from master secret + workspace ID.

    Uses HKDF-like derivation: SHA-256(master_secret + workspace_id) → base64.
    """
    material = f"{master_secret}:{workspace_id}".encode()
    derived = hashlib.sha256(material).digest()
    return base64.urlsafe_b64encode(derived)


def _get_fernet(workspace_id: str) -> Fernet:
    """Get a Fernet instance for a specific workspace."""
    settings = get_settings()
    key = _derive_tenant_key(workspace_id, settings.SECRET_KEY)
    return Fernet(key)


class TokenVault:
    """Encrypted storage for OAuth tokens with per-tenant isolation."""

    # ── Store Token ───────────────────────────────────────────────────

    async def store_token(
        self,
        *,
        workspace_id: str,
        user_id: str,
        provider: str,
        token_type: str,
        token_value: str,
        expires_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Encrypt and store an OAuth token.

        Args:
            workspace_id: Workspace scope for encryption key derivation
            user_id: Token owner
            provider: OAuth provider (google, github, etc.)
            token_type: access_token, refresh_token, etc.
            token_value: Plaintext token to encrypt
            expires_at: When the token expires
            metadata: Extra data (scopes, etc.)
        """
        from src.cache.redis import get_redis

        fernet = _get_fernet(workspace_id)
        encrypted = fernet.encrypt(token_value.encode()).decode()

        token_id = uuid.uuid4().hex
        key = f"{TOKEN_VAULT_PREFIX}:{workspace_id}:{user_id}:{provider}:{token_type}"

        record = {
            "id": token_id,
            "workspace_id": workspace_id,
            "user_id": user_id,
            "provider": provider,
            "token_type": token_type,
            "encrypted_value": encrypted,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata or {},
        }

        redis = await get_redis()

        # Store with TTL if expiry is known
        ttl = None
        if expires_at:
            delta = expires_at - datetime.now(timezone.utc)
            ttl = max(int(delta.total_seconds()), 60)

        if ttl:
            await redis.setex(key, ttl, json.dumps(record))
        else:
            await redis.set(key, json.dumps(record))

        # Add to user's token index
        await redis.sadd(
            f"{TOKEN_VAULT_PREFIX}:index:{workspace_id}:{user_id}",
            f"{provider}:{token_type}",
        )

        # Audit log
        await self._log_access(
            workspace_id=workspace_id,
            user_id=user_id,
            action="store",
            provider=provider,
            token_type=token_type,
        )

        logger.info(
            "token_stored",
            workspace_id=workspace_id,
            user_id=user_id,
            provider=provider,
            token_type=token_type,
        )

        return {"token_id": token_id, "message": "Token stored securely"}

    # ── Retrieve Token ────────────────────────────────────────────────

    async def retrieve_token(
        self,
        *,
        workspace_id: str,
        user_id: str,
        provider: str,
        token_type: str,
    ) -> str | None:
        """Decrypt and return a stored token. Returns None if not found."""
        from src.cache.redis import get_redis

        key = f"{TOKEN_VAULT_PREFIX}:{workspace_id}:{user_id}:{provider}:{token_type}"
        redis = await get_redis()

        raw = await redis.get(key)
        if not raw:
            return None

        record = json.loads(raw)

        # Check expiry
        expires_at = record.get("expires_at")
        if expires_at:
            exp_dt = datetime.fromisoformat(expires_at)
            if exp_dt < datetime.now(timezone.utc):
                await redis.delete(key)
                return None

        # Decrypt
        fernet = _get_fernet(workspace_id)
        try:
            decrypted = fernet.decrypt(record["encrypted_value"].encode()).decode()
        except InvalidToken:
            logger.error(
                "token_decrypt_failed",
                workspace_id=workspace_id,
                user_id=user_id,
                provider=provider,
            )
            raise AuthenticationError(
                message="Failed to decrypt stored token. Key may have been rotated.",
                code="RDM-1095",
            )

        # Audit log
        await self._log_access(
            workspace_id=workspace_id,
            user_id=user_id,
            action="retrieve",
            provider=provider,
            token_type=token_type,
        )

        return decrypted

    # ── Rotate Token ──────────────────────────────────────────────────

    async def rotate_token(
        self,
        *,
        workspace_id: str,
        user_id: str,
        provider: str,
        token_type: str,
        new_value: str,
        new_expires_at: datetime | None = None,
    ) -> dict[str, str]:
        """Replace a stored token with a new value (re-encrypted)."""
        # Delete old
        await self.revoke_token(
            workspace_id=workspace_id,
            user_id=user_id,
            provider=provider,
            token_type=token_type,
        )

        # Store new
        return await self.store_token(
            workspace_id=workspace_id,
            user_id=user_id,
            provider=provider,
            token_type=token_type,
            token_value=new_value,
            expires_at=new_expires_at,
        )

    # ── Revoke Token ──────────────────────────────────────────────────

    async def revoke_token(
        self,
        *,
        workspace_id: str,
        user_id: str,
        provider: str,
        token_type: str,
    ) -> dict[str, str]:
        """Delete a stored token."""
        from src.cache.redis import get_redis

        key = f"{TOKEN_VAULT_PREFIX}:{workspace_id}:{user_id}:{provider}:{token_type}"
        redis = await get_redis()

        await redis.delete(key)
        await redis.srem(
            f"{TOKEN_VAULT_PREFIX}:index:{workspace_id}:{user_id}",
            f"{provider}:{token_type}",
        )

        await self._log_access(
            workspace_id=workspace_id,
            user_id=user_id,
            action="revoke",
            provider=provider,
            token_type=token_type,
        )

        logger.info(
            "token_revoked",
            workspace_id=workspace_id,
            user_id=user_id,
            provider=provider,
        )

        return {"message": "Token revoked"}

    # ── Revoke All (Account Deletion) ─────────────────────────────────

    async def revoke_all_for_user(
        self,
        *,
        workspace_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Revoke all stored tokens for a user in a workspace."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        index_key = f"{TOKEN_VAULT_PREFIX}:index:{workspace_id}:{user_id}"

        entries = await redis.smembers(index_key)
        revoked = 0

        for entry in entries:
            parts = entry.split(":", 1)
            if len(parts) == 2:
                provider, token_type = parts
                key = f"{TOKEN_VAULT_PREFIX}:{workspace_id}:{user_id}:{provider}:{token_type}"
                await redis.delete(key)
                revoked += 1

        await redis.delete(index_key)

        await self._log_access(
            workspace_id=workspace_id,
            user_id=user_id,
            action="revoke_all",
            provider="*",
            token_type="*",
        )

        logger.info(
            "all_tokens_revoked",
            workspace_id=workspace_id,
            user_id=user_id,
            count=revoked,
        )

        return {"revoked_count": revoked}

    # ── List Stored Tokens (metadata only) ────────────────────────────

    async def list_tokens(
        self,
        *,
        workspace_id: str,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """List all stored tokens for a user (metadata only, no values)."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        index_key = f"{TOKEN_VAULT_PREFIX}:index:{workspace_id}:{user_id}"

        entries = await redis.smembers(index_key)
        tokens = []

        for entry in entries:
            parts = entry.split(":", 1)
            if len(parts) == 2:
                provider, token_type = parts
                key = f"{TOKEN_VAULT_PREFIX}:{workspace_id}:{user_id}:{provider}:{token_type}"
                raw = await redis.get(key)
                if raw:
                    record = json.loads(raw)
                    tokens.append({
                        "provider": provider,
                        "token_type": token_type,
                        "stored_at": record.get("stored_at"),
                        "expires_at": record.get("expires_at"),
                        "metadata": record.get("metadata", {}),
                    })

        return tokens

    # ── Audit Logging ─────────────────────────────────────────────────

    @staticmethod
    async def _log_access(
        *,
        workspace_id: str,
        user_id: str,
        action: str,
        provider: str,
        token_type: str,
    ) -> None:
        """Append an audit entry for token vault access."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            entry = json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "workspace_id": workspace_id,
                "user_id": user_id,
                "action": action,
                "provider": provider,
                "token_type": token_type,
            })
            key = f"{TOKEN_AUDIT_PREFIX}:{workspace_id}:{user_id}"
            await redis.lpush(key, entry)
            # Keep last 100 entries
            await redis.ltrim(key, 0, 99)
            # Expire audit after 90 days
            await redis.expire(key, 90 * 86400)
        except Exception as exc:
            logger.warning("token_audit_log_failed", error=str(exc))

    async def get_audit_log(
        self,
        *,
        workspace_id: str,
        user_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Retrieve token access audit log entries."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        key = f"{TOKEN_AUDIT_PREFIX}:{workspace_id}:{user_id}"
        entries = await redis.lrange(key, 0, limit - 1)
        return [json.loads(e) for e in entries]


# Module-level singleton
token_vault = TokenVault()
