"""TOTP Two-Factor Authentication service.

Provides:
    - TOTP setup: generate secret, QR code URI
    - Verify TOTP code (time-based with window tolerance)
    - Backup recovery codes (10 codes)
    - Enable/disable 2FA
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any
from urllib.parse import quote

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.errors.base import AuthenticationError, NotFoundError, ValidationError

logger = structlog.get_logger(__name__)

# TOTP parameters
TOTP_DIGITS = 6
TOTP_PERIOD = 30  # seconds
TOTP_WINDOW = 1   # allow +/- 1 period for clock skew
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 8


def _generate_secret(length: int = 20) -> str:
    """Generate a random base32-encoded secret."""
    random_bytes = secrets.token_bytes(length)
    return base64.b32encode(random_bytes).decode("ascii").rstrip("=")


def _generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    """Generate a set of one-time recovery codes."""
    codes = []
    for _ in range(count):
        code = secrets.token_hex(RECOVERY_CODE_LENGTH // 2).upper()
        # Format: XXXX-XXXX for readability
        formatted = f"{code[:4]}-{code[4:]}"
        codes.append(formatted)
    return codes


def _compute_totp(secret: str, time_step: int) -> str:
    """Compute TOTP value for a given time step (RFC 6238)."""
    # Decode base32 secret (re-pad if necessary)
    padding = "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(secret.upper() + padding)

    # Pack time step as big-endian 8-byte integer
    msg = struct.pack(">Q", time_step)

    # HMAC-SHA1
    digest = hmac.new(key, msg, hashlib.sha1).digest()

    # Dynamic truncation
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0]
    code = code & 0x7FFFFFFF
    code = code % (10**TOTP_DIGITS)

    return str(code).zfill(TOTP_DIGITS)


def verify_totp(secret: str, code: str, *, window: int = TOTP_WINDOW) -> bool:
    """Verify a TOTP code against the secret with time-window tolerance."""
    if not code or len(code) != TOTP_DIGITS:
        return False

    current_step = int(time.time()) // TOTP_PERIOD

    for offset in range(-window, window + 1):
        expected = _compute_totp(secret, current_step + offset)
        if hmac.compare_digest(expected, code):
            return True

    return False


def build_totp_uri(secret: str, email: str, issuer: str = "RDM") -> str:
    """Build otpauth:// URI for QR code generation."""
    return (
        f"otpauth://totp/{quote(issuer)}:{quote(email)}"
        f"?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


class TOTPService:
    """Manages TOTP 2FA lifecycle per user."""

    # ── Setup ─────────────────────────────────────────────────────────

    async def setup_totp(
        self,
        db: AsyncSession,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        """Generate TOTP secret and recovery codes (not yet enabled).

        The secret is stored in Redis temporarily until the user confirms
        by verifying their first code.
        """
        from src.models.user import User

        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError(message="User not found", code="RDM-1018")

        secret = _generate_secret()
        recovery_codes = _generate_recovery_codes()

        # Store pending setup in Redis (expires in 10 minutes)
        try:
            import json
            from src.cache.redis import get_redis

            redis = await get_redis()
            setup_data = json.dumps({
                "secret": secret,
                "recovery_codes": recovery_codes,
            })
            await redis.setex(f"rdm:totp_setup:{user_id}", 600, setup_data)
        except Exception as exc:
            logger.error("totp_setup_store_failed", error=str(exc))
            raise

        uri = build_totp_uri(secret, user.email)

        logger.info("totp_setup_initiated", user_id=user_id)

        return {
            "secret": secret,
            "qr_uri": uri,
            "recovery_codes": recovery_codes,
            "message": "Scan the QR code with your authenticator app, then verify with a code.",
        }

    # ── Verify & Enable ───────────────────────────────────────────────

    async def verify_and_enable(
        self,
        db: AsyncSession,
        *,
        user_id: str,
        code: str,
    ) -> dict[str, Any]:
        """Verify TOTP code during setup to enable 2FA.

        This confirms the user has successfully configured their authenticator.
        """
        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        setup_raw = await redis.get(f"rdm:totp_setup:{user_id}")

        if not setup_raw:
            raise AuthenticationError(
                message="No pending TOTP setup. Start setup first.",
                code="RDM-1070",
            )

        setup_data = json.loads(setup_raw)
        secret = setup_data["secret"]

        if not verify_totp(secret, code):
            raise AuthenticationError(
                message="Invalid TOTP code. Check your authenticator and try again.",
                code="RDM-1071",
            )

        # Store secret and hashed recovery codes permanently in Redis
        recovery_codes = setup_data["recovery_codes"]
        hashed_codes = [
            hashlib.sha256(c.encode()).hexdigest() for c in recovery_codes
        ]

        totp_data = json.dumps({
            "secret": secret,
            "recovery_codes": hashed_codes,
            "enabled_at": time.time(),
        })
        await redis.set(f"rdm:totp:{user_id}", totp_data)

        # Clean up pending setup
        await redis.delete(f"rdm:totp_setup:{user_id}")

        logger.info("totp_enabled", user_id=user_id)

        return {
            "enabled": True,
            "message": "Two-factor authentication enabled successfully.",
        }

    # ── Verify Code (Login) ───────────────────────────────────────────

    async def verify_code(
        self,
        *,
        user_id: str,
        code: str,
    ) -> bool:
        """Verify a TOTP code for an existing 2FA-enabled user.

        Also accepts recovery codes (one-time use).
        """
        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        totp_raw = await redis.get(f"rdm:totp:{user_id}")

        if not totp_raw:
            return False  # 2FA not enabled

        totp_data = json.loads(totp_raw)
        secret = totp_data["secret"]

        # Try TOTP first
        if verify_totp(secret, code):
            return True

        # Try recovery code
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        recovery_codes = totp_data.get("recovery_codes", [])
        if code_hash in recovery_codes:
            # Remove used recovery code
            recovery_codes.remove(code_hash)
            totp_data["recovery_codes"] = recovery_codes
            await redis.set(f"rdm:totp:{user_id}", json.dumps(totp_data))
            logger.warning("recovery_code_used", user_id=user_id)
            return True

        return False

    # ── Check if 2FA Enabled ──────────────────────────────────────────

    async def is_enabled(self, *, user_id: str) -> bool:
        """Check if 2FA is enabled for the user."""
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            return await redis.exists(f"rdm:totp:{user_id}") > 0
        except Exception:
            return False

    # ── Disable ───────────────────────────────────────────────────────

    async def disable_totp(
        self,
        *,
        user_id: str,
        code: str,
    ) -> dict[str, str]:
        """Disable 2FA after verifying current code."""
        is_valid = await self.verify_code(user_id=user_id, code=code)
        if not is_valid:
            raise AuthenticationError(
                message="Invalid code. Provide a valid TOTP or recovery code to disable 2FA.",
                code="RDM-1072",
            )

        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            await redis.delete(f"rdm:totp:{user_id}")
        except Exception as exc:
            logger.error("totp_disable_failed", error=str(exc))
            raise

        logger.info("totp_disabled", user_id=user_id)
        return {"message": "Two-factor authentication has been disabled."}

    # ── Regenerate Recovery Codes ─────────────────────────────────────

    async def regenerate_recovery_codes(
        self,
        *,
        user_id: str,
        code: str,
    ) -> dict[str, Any]:
        """Regenerate recovery codes after verifying current TOTP code."""
        is_valid = await self.verify_code(user_id=user_id, code=code)
        if not is_valid:
            raise AuthenticationError(
                message="Invalid code. Verify with TOTP to regenerate recovery codes.",
                code="RDM-1073",
            )

        import json
        from src.cache.redis import get_redis

        redis = await get_redis()
        totp_raw = await redis.get(f"rdm:totp:{user_id}")

        if not totp_raw:
            raise AuthenticationError(
                message="2FA is not enabled",
                code="RDM-1074",
            )

        totp_data = json.loads(totp_raw)
        new_codes = _generate_recovery_codes()
        hashed_codes = [
            hashlib.sha256(c.encode()).hexdigest() for c in new_codes
        ]
        totp_data["recovery_codes"] = hashed_codes
        await redis.set(f"rdm:totp:{user_id}", json.dumps(totp_data))

        logger.info("recovery_codes_regenerated", user_id=user_id)

        return {
            "recovery_codes": new_codes,
            "message": "New recovery codes generated. Store them securely.",
        }


# Module-level singleton
totp_service = TOTPService()
