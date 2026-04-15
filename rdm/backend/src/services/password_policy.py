"""Password policy service — configurable rules, account lockout, forced change.

Provides:
    - Configurable: min length, complexity, history
    - Account lockout after N failed attempts
    - Forced password change on first login
    - Password strength validation
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.errors.base import AuthenticationError, ValidationError
from src.services.auth import hash_password, verify_password

logger = structlog.get_logger(__name__)

# Default policy configuration
DEFAULT_POLICY: dict[str, Any] = {
    "min_length": 8,
    "max_length": 128,
    "require_uppercase": True,
    "require_lowercase": True,
    "require_digit": True,
    "require_special": True,
    "special_characters": "!@#$%^&*()_+-=[]{}|;:,.<>?",
    "password_history_count": 5,       # Reject last N passwords
    "max_failed_attempts": 5,          # Lock after N failures
    "lockout_duration_minutes": 15,    # How long to lock
    "force_change_on_first_login": True,
}


class PasswordPolicyService:
    """Validates passwords against configurable rules and manages lockout."""

    def __init__(self, policy: dict[str, Any] | None = None) -> None:
        self._policy = {**DEFAULT_POLICY, **(policy or {})}

    @property
    def policy(self) -> dict[str, Any]:
        return self._policy

    # ── Validate Password Strength ────────────────────────────────────

    def validate_password(self, password: str) -> list[str]:
        """Validate a password against the policy.

        Returns a list of validation errors (empty = valid).
        """
        errors: list[str] = []
        p = self._policy

        if len(password) < p["min_length"]:
            errors.append(f"Password must be at least {p['min_length']} characters")

        if len(password) > p["max_length"]:
            errors.append(f"Password must be at most {p['max_length']} characters")

        if p["require_uppercase"] and not re.search(r"[A-Z]", password):
            errors.append("Password must contain at least one uppercase letter")

        if p["require_lowercase"] and not re.search(r"[a-z]", password):
            errors.append("Password must contain at least one lowercase letter")

        if p["require_digit"] and not re.search(r"\d", password):
            errors.append("Password must contain at least one digit")

        if p["require_special"]:
            special = re.escape(p["special_characters"])
            if not re.search(f"[{special}]", password):
                errors.append("Password must contain at least one special character")

        # Check for common patterns
        if password.lower() in _COMMON_PASSWORDS:
            errors.append("Password is too common")

        return errors

    def validate_or_raise(self, password: str) -> None:
        """Validate password and raise ValidationError if invalid."""
        errors = self.validate_password(password)
        if errors:
            raise ValidationError(
                message="Password does not meet requirements",
                code="RDM-1090",
                detail={"errors": errors},
            )

    # ── Password History ──────────────────────────────────────────────

    async def check_password_history(
        self,
        *,
        user_id: str,
        new_password: str,
    ) -> bool:
        """Check if password was recently used. Returns True if it's a repeat."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            history_raw = await redis.get(f"rdm:password_history:{user_id}")
            if not history_raw:
                return False

            history = json.loads(history_raw)
            for old_hash in history:
                if verify_password(new_password, old_hash):
                    return True
        except Exception as exc:
            logger.warning("password_history_check_failed", error=str(exc))

        return False

    async def add_to_history(
        self,
        *,
        user_id: str,
        password_hash: str,
    ) -> None:
        """Add a password hash to the user's history."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            key = f"rdm:password_history:{user_id}"
            history_raw = await redis.get(key)
            history = json.loads(history_raw) if history_raw else []

            history.insert(0, password_hash)

            # Keep only the last N
            max_history = self._policy["password_history_count"]
            history = history[:max_history]

            await redis.set(key, json.dumps(history))
        except Exception as exc:
            logger.warning("password_history_store_failed", error=str(exc))

    # ── Account Lockout ───────────────────────────────────────────────

    async def record_failed_attempt(self, *, user_id: str) -> dict[str, Any]:
        """Record a failed login attempt. Returns lockout status."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        key = f"rdm:failed_attempts:{user_id}"
        lockout_key = f"rdm:lockout:{user_id}"

        # Check if already locked out
        if await redis.exists(lockout_key):
            ttl = await redis.ttl(lockout_key)
            raise AuthenticationError(
                message=f"Account is locked. Try again in {ttl} seconds.",
                code="RDM-1091",
                detail={"retry_after": ttl},
            )

        # Increment failed attempts
        attempts = await redis.incr(key)
        # Set expiry on first failure
        if attempts == 1:
            await redis.expire(key, self._policy["lockout_duration_minutes"] * 60)

        max_attempts = self._policy["max_failed_attempts"]

        if attempts >= max_attempts:
            # Lock the account
            lockout_seconds = self._policy["lockout_duration_minutes"] * 60
            await redis.setex(lockout_key, lockout_seconds, "1")
            await redis.delete(key)

            logger.warning(
                "account_locked",
                user_id=user_id,
                failed_attempts=attempts,
                lockout_minutes=self._policy["lockout_duration_minutes"],
            )

            raise AuthenticationError(
                message=f"Account locked after {max_attempts} failed attempts. "
                        f"Try again in {self._policy['lockout_duration_minutes']} minutes.",
                code="RDM-1091",
                detail={"retry_after": lockout_seconds},
            )

        remaining = max_attempts - attempts
        return {
            "failed_attempts": attempts,
            "remaining_attempts": remaining,
        }

    async def clear_failed_attempts(self, *, user_id: str) -> None:
        """Clear failed attempt counter on successful login."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            await redis.delete(f"rdm:failed_attempts:{user_id}")
            await redis.delete(f"rdm:lockout:{user_id}")
        except Exception:
            pass

    async def is_locked(self, *, user_id: str) -> bool:
        """Check if account is currently locked."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            return await redis.exists(f"rdm:lockout:{user_id}") > 0
        except Exception:
            return False

    # ── First Login Check ─────────────────────────────────────────────

    async def needs_password_change(self, *, user_id: str) -> bool:
        """Check if user needs to change password on first login."""
        if not self._policy["force_change_on_first_login"]:
            return False

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            return await redis.exists(f"rdm:force_password_change:{user_id}") > 0
        except Exception:
            return False

    async def set_force_password_change(self, *, user_id: str) -> None:
        """Flag a user to change password on next login."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            await redis.set(f"rdm:force_password_change:{user_id}", "1")
        except Exception as exc:
            logger.warning("force_password_change_set_failed", error=str(exc))

    async def clear_force_password_change(self, *, user_id: str) -> None:
        """Clear the forced password change flag."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            await redis.delete(f"rdm:force_password_change:{user_id}")
        except Exception:
            pass


# Common passwords (top 20 — expand in production)
_COMMON_PASSWORDS: set[str] = {
    "password", "12345678", "123456789", "1234567890", "qwerty",
    "abc12345", "password1", "iloveyou", "sunshine", "princess",
    "football", "charlie", "access14", "shadow14", "master12",
    "dragon12", "mustang1", "letmein1", "baseball", "trustno1",
}


# Module-level singleton
password_policy_service = PasswordPolicyService()
