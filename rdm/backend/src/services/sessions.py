"""Session management service — track active sessions, force logout.

Provides:
    - Track active sessions (device, IP, user agent, last active)
    - Force logout from specific session
    - List all sessions for a user
    - Prune expired sessions
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog

from src.errors.base import NotFoundError

logger = structlog.get_logger(__name__)

SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days (matches refresh token TTL)
SESSION_KEY_PREFIX = "rdm:session"
USER_SESSIONS_PREFIX = "rdm:user_sessions"


def _parse_user_agent(ua: str) -> dict[str, str]:
    """Extract device/browser info from User-Agent string (basic parsing)."""
    ua_lower = ua.lower()

    # Detect platform
    if "iphone" in ua_lower or "ipad" in ua_lower:
        platform = "iOS"
    elif "android" in ua_lower:
        platform = "Android"
    elif "macintosh" in ua_lower or "mac os" in ua_lower:
        platform = "macOS"
    elif "windows" in ua_lower:
        platform = "Windows"
    elif "linux" in ua_lower:
        platform = "Linux"
    else:
        platform = "Unknown"

    # Detect browser
    if "chrome" in ua_lower and "edg" not in ua_lower:
        browser = "Chrome"
    elif "firefox" in ua_lower:
        browser = "Firefox"
    elif "safari" in ua_lower and "chrome" not in ua_lower:
        browser = "Safari"
    elif "edg" in ua_lower:
        browser = "Edge"
    else:
        browser = "Unknown"

    return {"platform": platform, "browser": browser}


class SessionService:
    """Manages user sessions stored in Redis."""

    # ── Create Session ────────────────────────────────────────────────

    async def create_session(
        self,
        *,
        user_id: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
        refresh_token_jti: str | None = None,
    ) -> dict[str, Any]:
        """Create a new session record when user logs in."""
        from src.cache.redis import get_redis

        session_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)

        device_info = _parse_user_agent(user_agent or "")

        session_data = {
            "id": session_id,
            "user_id": user_id,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "platform": device_info["platform"],
            "browser": device_info["browser"],
            "refresh_token_jti": refresh_token_jti,
            "created_at": now.isoformat(),
            "last_active_at": now.isoformat(),
            "is_current": True,
        }

        redis = await get_redis()

        # Store session data
        await redis.setex(
            f"{SESSION_KEY_PREFIX}:{session_id}",
            SESSION_TTL_SECONDS,
            json.dumps(session_data),
        )

        # Add to user's session set
        await redis.sadd(f"{USER_SESSIONS_PREFIX}:{user_id}", session_id)
        await redis.expire(f"{USER_SESSIONS_PREFIX}:{user_id}", SESSION_TTL_SECONDS)

        logger.info(
            "session_created",
            session_id=session_id,
            user_id=user_id,
            platform=device_info["platform"],
        )

        return session_data

    # ── List Sessions ─────────────────────────────────────────────────

    async def list_sessions(
        self,
        *,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """List all active sessions for a user."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        session_ids = await redis.smembers(f"{USER_SESSIONS_PREFIX}:{user_id}")

        sessions = []
        expired_ids = []

        for sid in session_ids:
            raw = await redis.get(f"{SESSION_KEY_PREFIX}:{sid}")
            if raw:
                data = json.loads(raw)
                sessions.append({
                    "id": data["id"],
                    "ip_address": data.get("ip_address"),
                    "platform": data.get("platform"),
                    "browser": data.get("browser"),
                    "created_at": data.get("created_at"),
                    "last_active_at": data.get("last_active_at"),
                    "is_current": data.get("is_current", False),
                })
            else:
                expired_ids.append(sid)

        # Cleanup expired session IDs from the set
        if expired_ids:
            await redis.srem(f"{USER_SESSIONS_PREFIX}:{user_id}", *expired_ids)

        # Sort by last active (most recent first)
        sessions.sort(key=lambda s: s.get("last_active_at", ""), reverse=True)
        return sessions

    # ── Update Last Active ────────────────────────────────────────────

    async def touch_session(
        self,
        *,
        session_id: str,
    ) -> None:
        """Update the last_active_at timestamp for a session."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        raw = await redis.get(f"{SESSION_KEY_PREFIX}:{session_id}")

        if raw:
            data = json.loads(raw)
            data["last_active_at"] = datetime.now(timezone.utc).isoformat()
            ttl = await redis.ttl(f"{SESSION_KEY_PREFIX}:{session_id}")
            if ttl > 0:
                await redis.setex(
                    f"{SESSION_KEY_PREFIX}:{session_id}",
                    ttl,
                    json.dumps(data),
                )

    # ── Destroy Session ───────────────────────────────────────────────

    async def destroy_session(
        self,
        *,
        user_id: str,
        session_id: str,
    ) -> dict[str, str]:
        """Force logout from a specific session."""
        from src.cache.redis import get_redis

        redis = await get_redis()

        # Verify session exists and belongs to user
        raw = await redis.get(f"{SESSION_KEY_PREFIX}:{session_id}")
        if not raw:
            raise NotFoundError(message="Session not found", code="RDM-5030")

        data = json.loads(raw)
        if data.get("user_id") != user_id:
            raise NotFoundError(message="Session not found", code="RDM-5030")

        # Revoke the associated refresh token JTI
        refresh_jti = data.get("refresh_token_jti")
        if refresh_jti:
            await redis.setex(f"rdm:revoked_jti:{refresh_jti}", SESSION_TTL_SECONDS, "1")

        # Delete session
        await redis.delete(f"{SESSION_KEY_PREFIX}:{session_id}")
        await redis.srem(f"{USER_SESSIONS_PREFIX}:{user_id}", session_id)

        logger.info(
            "session_destroyed",
            session_id=session_id,
            user_id=user_id,
        )
        return {"message": "Session terminated"}

    # ── Destroy All Sessions ──────────────────────────────────────────

    async def destroy_all_sessions(
        self,
        *,
        user_id: str,
        except_session_id: str | None = None,
    ) -> dict[str, Any]:
        """Force logout from all sessions (optionally keep current)."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        session_ids = await redis.smembers(f"{USER_SESSIONS_PREFIX}:{user_id}")

        destroyed = 0
        for sid in session_ids:
            if sid == except_session_id:
                continue

            raw = await redis.get(f"{SESSION_KEY_PREFIX}:{sid}")
            if raw:
                data = json.loads(raw)
                refresh_jti = data.get("refresh_token_jti")
                if refresh_jti:
                    await redis.setex(
                        f"rdm:revoked_jti:{refresh_jti}",
                        SESSION_TTL_SECONDS,
                        "1",
                    )

            await redis.delete(f"{SESSION_KEY_PREFIX}:{sid}")
            await redis.srem(f"{USER_SESSIONS_PREFIX}:{user_id}", sid)
            destroyed += 1

        logger.info(
            "all_sessions_destroyed",
            user_id=user_id,
            count=destroyed,
        )
        return {
            "message": f"Terminated {destroyed} session(s)",
            "destroyed_count": destroyed,
        }


# Module-level singleton
session_service = SessionService()
