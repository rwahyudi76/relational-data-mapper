"""API Key management service.

Provides:
    - Generate API keys scoped to a workspace + role
    - Key rotation and expiry dates
    - Usage tracking
    - Validate, list, revoke keys
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.errors.base import AuthenticationError, NotFoundError, ValidationError

logger = structlog.get_logger(__name__)

# API key format: rdm_<environment>_<random>
API_KEY_PREFIX = "rdm"
API_KEY_LENGTH = 48  # bytes of randomness


def _generate_api_key(env: str = "live") -> str:
    """Generate a prefixed API key: rdm_live_<random hex>."""
    random_part = secrets.token_hex(API_KEY_LENGTH // 2)
    return f"{API_KEY_PREFIX}_{env}_{random_part}"


def _hash_key(key: str) -> str:
    """SHA-256 hash of API key for storage (never store plaintext)."""
    return hashlib.sha256(key.encode()).hexdigest()


class APIKeyService:
    """CRUD + validation for API keys stored in Redis."""

    # ── Create ────────────────────────────────────────────────────────

    async def create_key(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        user_id: str,
        name: str,
        role: str = "viewer",
        expires_in_days: int | None = 90,
    ) -> dict[str, Any]:
        """Generate a new API key scoped to a workspace.

        The plaintext key is returned ONCE. Only the hash is stored.
        """
        import json
        from src.cache.redis import get_redis

        if role not in ("admin", "editor", "viewer"):
            raise ValidationError(
                message=f"Invalid API key role: {role}. Use admin, editor, or viewer.",
                code="RDM-5020",
            )

        key_id = uuid.uuid4().hex
        plaintext_key = _generate_api_key()
        key_hash = _hash_key(plaintext_key)

        expires_at = None
        ttl = None
        if expires_in_days:
            expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days)
            ttl = expires_in_days * 86400

        key_data = {
            "id": key_id,
            "name": name,
            "key_hash": key_hash,
            "workspace_id": workspace_id,
            "user_id": user_id,
            "role": role,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "last_used_at": None,
            "usage_count": 0,
            "is_active": True,
        }

        redis = await get_redis()

        # Store by hash for O(1) lookup during validation
        await redis.set(
            f"rdm:api_key:{key_hash}",
            json.dumps(key_data),
            ex=ttl,
        )

        # Store in workspace's key list for management
        await redis.sadd(f"rdm:api_keys:{workspace_id}", key_id)

        # Store key metadata by ID for CRUD
        await redis.set(
            f"rdm:api_key_meta:{key_id}",
            json.dumps(key_data),
            ex=ttl,
        )

        logger.info(
            "api_key_created",
            key_id=key_id,
            workspace_id=workspace_id,
            role=role,
        )

        return {
            "id": key_id,
            "key": plaintext_key,  # Returned only once
            "name": name,
            "role": role,
            "workspace_id": workspace_id,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "message": "Store this key securely. It will not be shown again.",
        }

    # ── Validate ──────────────────────────────────────────────────────

    async def validate_key(
        self,
        db: AsyncSession,
        *,
        key: str,
    ) -> dict[str, Any] | None:
        """Validate an API key and return its metadata, or None if invalid."""
        import json
        from src.cache.redis import get_redis

        key_hash = _hash_key(key)
        redis = await get_redis()

        raw = await redis.get(f"rdm:api_key:{key_hash}")
        if not raw:
            return None

        key_data = json.loads(raw)

        if not key_data.get("is_active"):
            return None

        # Check expiry
        expires_at = key_data.get("expires_at")
        if expires_at:
            exp_dt = datetime.fromisoformat(expires_at)
            if exp_dt < datetime.now(timezone.utc):
                return None

        # Update usage tracking (fire-and-forget)
        try:
            key_data["last_used_at"] = datetime.now(timezone.utc).isoformat()
            key_data["usage_count"] = key_data.get("usage_count", 0) + 1
            await redis.set(f"rdm:api_key:{key_hash}", json.dumps(key_data))
        except Exception:
            pass

        return key_data

    # ── List Keys ─────────────────────────────────────────────────────

    async def list_keys(
        self,
        *,
        workspace_id: str,
    ) -> list[dict[str, Any]]:
        """List all API keys for a workspace (without plaintext keys)."""
        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        key_ids = await redis.smembers(f"rdm:api_keys:{workspace_id}")

        keys = []
        for kid in key_ids:
            raw = await redis.get(f"rdm:api_key_meta:{kid}")
            if raw:
                data = json.loads(raw)
                keys.append({
                    "id": data["id"],
                    "name": data["name"],
                    "role": data["role"],
                    "created_at": data.get("created_at"),
                    "expires_at": data.get("expires_at"),
                    "last_used_at": data.get("last_used_at"),
                    "usage_count": data.get("usage_count", 0),
                    "is_active": data.get("is_active", True),
                })
        return keys

    # ── Revoke ────────────────────────────────────────────────────────

    async def revoke_key(
        self,
        *,
        key_id: str,
        workspace_id: str,
    ) -> dict[str, str]:
        """Revoke an API key by ID."""
        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        raw = await redis.get(f"rdm:api_key_meta:{key_id}")

        if not raw:
            raise NotFoundError(message="API key not found", code="RDM-5021")

        key_data = json.loads(raw)

        if key_data.get("workspace_id") != workspace_id:
            raise NotFoundError(message="API key not found in this workspace", code="RDM-5022")

        # Deactivate in both stores
        key_data["is_active"] = False
        await redis.set(f"rdm:api_key_meta:{key_id}", json.dumps(key_data))

        key_hash = key_data.get("key_hash")
        if key_hash:
            hash_raw = await redis.get(f"rdm:api_key:{key_hash}")
            if hash_raw:
                hash_data = json.loads(hash_raw)
                hash_data["is_active"] = False
                await redis.set(f"rdm:api_key:{key_hash}", json.dumps(hash_data))

        # Remove from workspace set
        await redis.srem(f"rdm:api_keys:{workspace_id}", key_id)

        logger.info("api_key_revoked", key_id=key_id, workspace_id=workspace_id)
        return {"message": "API key revoked"}

    # ── Rotate ────────────────────────────────────────────────────────

    async def rotate_key(
        self,
        db: AsyncSession,
        *,
        key_id: str,
        workspace_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Rotate an API key: revoke old, create new with same settings."""
        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        raw = await redis.get(f"rdm:api_key_meta:{key_id}")

        if not raw:
            raise NotFoundError(message="API key not found", code="RDM-5021")

        old_data = json.loads(raw)

        if old_data.get("workspace_id") != workspace_id:
            raise NotFoundError(message="API key not found in this workspace", code="RDM-5022")

        # Revoke old key
        await self.revoke_key(key_id=key_id, workspace_id=workspace_id)

        # Create new key with same settings
        expires_days = None
        if old_data.get("expires_at"):
            # Keep same TTL from now
            expires_days = 90

        new_key = await self.create_key(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            name=f"{old_data['name']} (rotated)",
            role=old_data.get("role", "viewer"),
            expires_in_days=expires_days,
        )

        logger.info("api_key_rotated", old_key_id=key_id, new_key_id=new_key["id"])
        return new_key


# Module-level singleton
api_key_service = APIKeyService()
