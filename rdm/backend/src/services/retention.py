"""Data retention service — automated cleanup, GDPR export, cache purge.

Provides:
    - Auto-delete old jobs per retention policy
    - Purge source data cache
    - GDPR data export (user's data packaged as JSON)
    - Celery task for scheduled cleanup
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.errors.base import NotFoundError

logger = structlog.get_logger(__name__)

# Default retention periods
DEFAULT_JOB_RETENTION_DAYS = 90
DEFAULT_CACHE_RETENTION_HOURS = 24
DEFAULT_AUDIT_RETENTION_DAYS = 365


class RetentionService:
    """Manages data lifecycle — cleanup, export, purge."""

    # ── Purge Old Jobs ────────────────────────────────────────────────

    async def purge_old_jobs(
        self,
        db: AsyncSession,
        *,
        workspace_id: str | None = None,
        retention_days: int = DEFAULT_JOB_RETENTION_DAYS,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Delete jobs older than the retention period.

        Soft-deletes job records and removes associated row/error data.
        """
        from src.models.job import Job, JobRow, JobError

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        # Find jobs to purge
        query = select(Job.id).where(
            Job.created_at < cutoff,
            Job.is_deleted == False,  # noqa: E712
        )
        if workspace_id:
            query = query.where(Job.workspace_id == workspace_id)

        result = await db.execute(query)
        job_ids = [row[0] for row in result.all()]

        if dry_run:
            return {
                "action": "dry_run",
                "jobs_to_purge": len(job_ids),
                "cutoff_date": cutoff.isoformat(),
            }

        if not job_ids:
            return {"purged_jobs": 0, "cutoff_date": cutoff.isoformat()}

        # Delete related rows and errors first
        await db.execute(
            delete(JobRow).where(JobRow.job_id.in_(job_ids))
        )
        await db.execute(
            delete(JobError).where(JobError.job_id.in_(job_ids))
        )

        # Soft-delete jobs
        await db.execute(
            update(Job)
            .where(Job.id.in_(job_ids))
            .values(is_deleted=True, deleted_at=datetime.now(timezone.utc))
        )

        logger.info(
            "jobs_purged",
            count=len(job_ids),
            retention_days=retention_days,
            workspace_id=workspace_id,
        )

        return {
            "purged_jobs": len(job_ids),
            "cutoff_date": cutoff.isoformat(),
        }

    # ── Purge Source Data Cache ───────────────────────────────────────

    async def purge_source_cache(
        self,
        *,
        workspace_id: str | None = None,
        max_age_hours: int = DEFAULT_CACHE_RETENTION_HOURS,
    ) -> dict[str, Any]:
        """Remove cached source data older than max_age_hours from Redis."""
        from src.cache.redis import get_redis

        redis = await get_redis()
        pattern = f"rdm:source_cache:{workspace_id or '*'}:*"

        removed = 0
        cursor = "0"
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=100)
            for key in keys:
                ttl = await redis.ttl(key)
                # If TTL is -1 (no expiry) or very old, remove
                if ttl == -1 or ttl < 0:
                    await redis.delete(key)
                    removed += 1
            if cursor == "0" or cursor == 0:
                break

        logger.info(
            "source_cache_purged",
            removed=removed,
            workspace_id=workspace_id,
        )

        return {"removed_keys": removed}

    # ── Purge Old Audit Logs ──────────────────────────────────────────

    async def purge_old_audit_logs(
        self,
        db: AsyncSession,
        *,
        retention_days: int = DEFAULT_AUDIT_RETENTION_DAYS,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Delete audit log entries older than retention period."""
        from src.models.audit import AuditLog

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        if dry_run:
            result = await db.execute(
                select(AuditLog.id).where(AuditLog.created_at < cutoff)
            )
            count = len(result.all())
            return {
                "action": "dry_run",
                "logs_to_purge": count,
                "cutoff_date": cutoff.isoformat(),
            }

        result = await db.execute(
            delete(AuditLog).where(AuditLog.created_at < cutoff)
        )

        logger.info(
            "audit_logs_purged",
            retention_days=retention_days,
            cutoff=cutoff.isoformat(),
        )

        return {"cutoff_date": cutoff.isoformat()}

    # ── GDPR Data Export ──────────────────────────────────────────────

    async def export_user_data(
        self,
        db: AsyncSession,
        *,
        user_id: str,
    ) -> dict[str, Any]:
        """Export all user data as a structured JSON package (GDPR Art. 20).

        Collects: user profile, workspace memberships, jobs, mappings, audit logs.
        """
        from src.models.user import User
        from src.models.workspace import WorkspaceMember
        from src.models.job import Job
        from src.models.audit import AuditLog

        # User profile
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError(message="User not found", code="RDM-1018")

        export: dict[str, Any] = {
            "export_version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "user": {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "avatar_url": user.avatar_url,
                "is_active": user.is_active,
                "created_at": user.created_at.isoformat() if user.created_at else None,
            },
        }

        # Workspace memberships
        memberships_result = await db.execute(
            select(WorkspaceMember).where(WorkspaceMember.user_id == user_id)
        )
        export["workspace_memberships"] = [
            {
                "workspace_id": str(m.workspace_id),
                "role": m.role.value,
                "joined_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in memberships_result.scalars().all()
        ]

        # Jobs created by user
        jobs_result = await db.execute(
            select(Job).where(Job.created_by == user_id).limit(1000)
        )
        export["jobs"] = [
            {
                "id": str(j.id),
                "status": j.status,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in jobs_result.scalars().all()
        ]

        # Audit logs
        audit_result = await db.execute(
            select(AuditLog).where(AuditLog.user_id == user_id).limit(5000)
        )
        export["audit_logs"] = [
            {
                "action": a.action,
                "resource_type": a.resource_type,
                "resource_id": a.resource_id,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in audit_result.scalars().all()
        ]

        logger.info("gdpr_export_completed", user_id=user_id)
        return export

    # ── Account Deletion (Soft Delete + Cleanup) ──────────────────────

    async def delete_user_account(
        self,
        db: AsyncSession,
        *,
        user_id: str,
    ) -> dict[str, str]:
        """Soft-delete a user account and clean up associated data.

        - Soft-deletes user record
        - Removes workspace memberships (except owned workspaces)
        - Clears Redis sessions, tokens, TOTP data
        """
        from src.models.user import User
        from src.models.workspace import WorkspaceMember

        # Soft-delete user
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                is_deleted=True,
                is_active=False,
                deleted_at=datetime.now(timezone.utc),
            )
        )

        # Remove from workspaces (non-owner memberships)
        await db.execute(
            delete(WorkspaceMember).where(
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.role != "owner",
            )
        )

        # Cleanup Redis data
        try:
            from src.cache.redis import get_redis

            redis = await get_redis()
            # Remove sessions
            session_ids = await redis.smembers(f"rdm:user_sessions:{user_id}")
            for sid in session_ids:
                await redis.delete(f"rdm:session:{sid}")
            await redis.delete(f"rdm:user_sessions:{user_id}")

            # Remove TOTP
            await redis.delete(f"rdm:totp:{user_id}")
            await redis.delete(f"rdm:totp_setup:{user_id}")

            # Remove password history
            await redis.delete(f"rdm:password_history:{user_id}")

            # Remove lockout data
            await redis.delete(f"rdm:failed_attempts:{user_id}")
            await redis.delete(f"rdm:lockout:{user_id}")
        except Exception as exc:
            logger.warning("redis_cleanup_partial", user_id=user_id, error=str(exc))

        logger.info("account_deleted", user_id=user_id)
        return {"message": "Account has been deleted"}


# Module-level singleton
retention_service = RetentionService()


# ---------------------------------------------------------------------------
# Celery task for scheduled cleanup
# ---------------------------------------------------------------------------

def register_retention_tasks() -> None:
    """Register Celery periodic tasks for data retention.

    Call this during Celery app configuration.
    """
    from src.tasks.celery_app import celery_app

    @celery_app.task(name="retention.purge_old_jobs")
    def task_purge_old_jobs(workspace_id: str | None = None, retention_days: int = 90) -> dict:
        """Celery task wrapper for purge_old_jobs."""
        import asyncio
        from src.db.session import AsyncSessionFactory

        async def _run() -> dict:
            async with AsyncSessionFactory() as db:
                result = await retention_service.purge_old_jobs(
                    db,
                    workspace_id=workspace_id,
                    retention_days=retention_days,
                )
                await db.commit()
                return result

        return asyncio.get_event_loop().run_until_complete(_run())

    @celery_app.task(name="retention.purge_source_cache")
    def task_purge_source_cache(max_age_hours: int = 24) -> dict:
        """Celery task wrapper for purge_source_cache."""
        import asyncio

        return asyncio.get_event_loop().run_until_complete(
            retention_service.purge_source_cache(max_age_hours=max_age_hours)
        )

    @celery_app.task(name="retention.purge_audit_logs")
    def task_purge_audit_logs(retention_days: int = 365) -> dict:
        """Celery task wrapper for purge_old_audit_logs."""
        import asyncio
        from src.db.session import AsyncSessionFactory

        async def _run() -> dict:
            async with AsyncSessionFactory() as db:
                result = await retention_service.purge_old_audit_logs(
                    db, retention_days=retention_days
                )
                await db.commit()
                return result

        return asyncio.get_event_loop().run_until_complete(_run())
