"""API route registration."""

from fastapi import APIRouter

from src.routes.admin import router as admin_router
from src.routes.analytics import router as analytics_router
from src.routes.api_keys import router as api_keys_router
from src.routes.audit import router as audit_router
from src.routes.auth import router as auth_router
from src.routes.connections import router as connections_router
from src.routes.databases import router as databases_router
from src.routes.health import router as health_router
from src.routes.jobs import router as jobs_router
from src.routes.profile import router as profile_router
from src.routes.schema import router as schema_router
from src.routes.sources import router as sources_router
from src.routes.sse import router as sse_router
from src.routes.transform_test import router as transform_router
from src.routes.workspace import invite_router as invites_router
from src.routes.workspace import router as workspaces_router

api_v1_router = APIRouter(prefix="/api/v1")

# Register all v1 routes here
api_v1_router.include_router(connections_router)
api_v1_router.include_router(databases_router)
api_v1_router.include_router(schema_router)
api_v1_router.include_router(sources_router)
api_v1_router.include_router(transform_router)
api_v1_router.include_router(jobs_router)
api_v1_router.include_router(sse_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(profile_router)
api_v1_router.include_router(workspaces_router)
api_v1_router.include_router(invites_router)
api_v1_router.include_router(api_keys_router)
api_v1_router.include_router(audit_router)
api_v1_router.include_router(analytics_router)
api_v1_router.include_router(admin_router)
# api_v1_router.include_router(projects_router, prefix="/projects", tags=["projects"])
# api_v1_router.include_router(mappings_router, prefix="/mappings", tags=["mappings"])
# api_v1_router.include_router(templates_router, prefix="/templates", tags=["templates"])

__all__ = ["api_v1_router", "health_router"]
