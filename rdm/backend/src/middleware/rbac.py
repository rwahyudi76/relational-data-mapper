"""Role-Based Access Control (RBAC) middleware and decorators.

Permission model: resource + action (e.g. "project:create", "mapping:delete").
Predefined roles: admin, editor, viewer — each with a set of allowed permissions.
Supports both JWT-authenticated users and API keys with scoped permissions.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import Request
from sqlalchemy import select

from src.errors.base import AuthorizationError

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Permission definitions
# ---------------------------------------------------------------------------

# resource:action pairs
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "workspace:read", "workspace:update", "workspace:delete", "workspace:manage_members",
        "project:create", "project:read", "project:update", "project:delete",
        "connection:create", "connection:read", "connection:update", "connection:delete",
        "mapping:create", "mapping:read", "mapping:update", "mapping:delete",
        "job:create", "job:read", "job:cancel", "job:delete",
        "template:create", "template:read", "template:update", "template:delete",
        "api_key:create", "api_key:read", "api_key:revoke",
        "audit:read",
        "settings:read", "settings:update",
    },
    "admin": {
        "workspace:read", "workspace:update", "workspace:manage_members",
        "project:create", "project:read", "project:update", "project:delete",
        "connection:create", "connection:read", "connection:update", "connection:delete",
        "mapping:create", "mapping:read", "mapping:update", "mapping:delete",
        "job:create", "job:read", "job:cancel", "job:delete",
        "template:create", "template:read", "template:update", "template:delete",
        "api_key:create", "api_key:read", "api_key:revoke",
        "audit:read",
        "settings:read",
    },
    "editor": {
        "workspace:read",
        "project:create", "project:read", "project:update",
        "connection:create", "connection:read", "connection:update",
        "mapping:create", "mapping:read", "mapping:update",
        "job:create", "job:read", "job:cancel",
        "template:create", "template:read", "template:update",
        "audit:read",
    },
    "viewer": {
        "workspace:read",
        "project:read",
        "connection:read",
        "mapping:read",
        "job:read",
        "template:read",
    },
}


def get_permissions_for_role(role: str) -> set[str]:
    """Return the permission set for a given role name."""
    return ROLE_PERMISSIONS.get(role, set())


def has_permission(role: str, permission: str) -> bool:
    """Check if a role grants a specific permission."""
    return permission in get_permissions_for_role(role)


# ---------------------------------------------------------------------------
# Dependency-based permission check (for FastAPI route dependencies)
# ---------------------------------------------------------------------------

class PermissionChecker:
    """FastAPI dependency that checks workspace-level RBAC permissions.

    Usage in routes:
        @router.post("/projects", dependencies=[Depends(PermissionChecker("project:create"))])
        async def create_project(...):
    """

    def __init__(self, permission: str) -> None:
        self.permission = permission

    async def __call__(self, request: Request) -> None:
        # Superusers bypass RBAC
        claims = getattr(request.state, "user_claims", {})
        if claims.get("is_superuser"):
            return

        # API key auth — check key permissions
        auth_method = getattr(request.state, "auth_method", None)
        if auth_method == "api_key":
            await self._check_api_key_permission(request)
            return

        # JWT auth — resolve workspace role from DB
        user_id = getattr(request.state, "user_id", None)
        if not user_id:
            raise AuthorizationError(
                message="Authentication required",
                code="RDM-1001",
            )

        workspace_id = self._extract_workspace_id(request)
        if not workspace_id:
            raise AuthorizationError(
                message="Workspace context required for this operation",
                code="RDM-1030",
            )

        # Resolve role from workspace membership
        role = await self._get_user_workspace_role(request, user_id, workspace_id)
        if not role:
            raise AuthorizationError(
                message="You are not a member of this workspace",
                code="RDM-1031",
            )

        if not has_permission(role, self.permission):
            logger.warning(
                "permission_denied",
                user_id=user_id,
                workspace_id=workspace_id,
                role=role,
                required=self.permission,
            )
            raise AuthorizationError(
                message=f"Insufficient permissions. Required: {self.permission}",
                code="RDM-1002",
            )

    async def _check_api_key_permission(self, request: Request) -> None:
        """Validate API key and check its scoped permissions."""
        api_key = getattr(request.state, "api_key", None)
        if not api_key:
            raise AuthorizationError(message="API key required", code="RDM-1040")

        try:
            from src.db.session import AsyncSessionFactory
            from src.services.api_keys import api_key_service

            async with AsyncSessionFactory() as db:
                key_data = await api_key_service.validate_key(db, key=api_key)
                if not key_data:
                    raise AuthorizationError(
                        message="Invalid or expired API key",
                        code="RDM-1041",
                    )

                # Check role-based permissions from the key's role
                key_role = key_data.get("role", "viewer")
                if not has_permission(key_role, self.permission):
                    raise AuthorizationError(
                        message=f"API key lacks permission: {self.permission}",
                        code="RDM-1042",
                    )

                # Inject context
                request.state.user_id = key_data.get("user_id")
                request.state.workspace_id = key_data.get("workspace_id")
        except AuthorizationError:
            raise
        except Exception as exc:
            logger.error("api_key_validation_error", error=str(exc))
            raise AuthorizationError(
                message="API key validation failed",
                code="RDM-1043",
            ) from exc

    @staticmethod
    def _extract_workspace_id(request: Request) -> str | None:
        """Extract workspace_id from path params, query params, or header."""
        # Path parameter
        workspace_id = request.path_params.get("workspace_id")
        if workspace_id:
            return str(workspace_id)

        # Query parameter
        workspace_id = request.query_params.get("workspace_id")
        if workspace_id:
            return workspace_id

        # Header
        workspace_id = request.headers.get("X-Workspace-ID")
        if workspace_id:
            return workspace_id

        # Already set in state (e.g., from API key)
        return getattr(request.state, "workspace_id", None)

    @staticmethod
    async def _get_user_workspace_role(
        request: Request,
        user_id: str,
        workspace_id: str,
    ) -> str | None:
        """Query the workspace_members table for the user's role."""
        from src.db.session import AsyncSessionFactory
        from src.models.workspace import WorkspaceMember

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(WorkspaceMember.role).where(
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.workspace_id == workspace_id,
                )
            )
            row = result.scalar_one_or_none()
            return row.value if row else None


# ---------------------------------------------------------------------------
# Decorator shorthand
# ---------------------------------------------------------------------------

def require_permission(permission: str) -> Callable:
    """Decorator for route functions that checks a permission.

    Usage:
        @router.post("/projects")
        @require_permission("project:create")
        async def create_project(request: Request, ...):
    """

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Find the Request object in args/kwargs
            request = kwargs.get("request")
            if request is None:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break

            if request is None:
                raise AuthorizationError(
                    message="Request object not found — cannot check permissions",
                    code="RDM-1050",
                )

            checker = PermissionChecker(permission)
            await checker(request)
            return await func(*args, **kwargs)

        return wrapper

    return decorator
