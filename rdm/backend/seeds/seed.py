"""Seed script — populates the database with development data.

Usage:
    python -m seeds.seed
"""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.session import AsyncSessionFactory, async_engine
from src.db.base import Base
from src.models.user import User
from src.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from src.models.connection import Connection, DatabaseType, ConnectionRole
from src.models.project import Project, ProjectStatus
from src.models.template import Template


async def seed_database() -> None:
    """Create seed data for development."""
    print("Seeding database...")

    async with AsyncSessionFactory() as session:
        # Check if already seeded
        result = await session.execute(text("SELECT COUNT(*) FROM users"))
        count = result.scalar()
        if count and count > 0:
            print("Database already seeded. Skipping.")
            return

        # ── Users ────────────────────────────────────────────────────
        admin_id = uuid.uuid4()
        dev_id = uuid.uuid4()
        viewer_id = uuid.uuid4()

        admin = User(
            id=admin_id,
            email="admin@rdm.dev",
            full_name="Admin User",
            is_active=True,
            is_superuser=True,
            password_hash="$2b$12$placeholder_hash_for_seed_data",
        )
        developer = User(
            id=dev_id,
            email="dev@rdm.dev",
            full_name="Developer User",
            is_active=True,
            is_superuser=False,
            password_hash="$2b$12$placeholder_hash_for_seed_data",
        )
        viewer = User(
            id=viewer_id,
            email="viewer@rdm.dev",
            full_name="Viewer User",
            is_active=True,
            is_superuser=False,
            password_hash="$2b$12$placeholder_hash_for_seed_data",
        )
        session.add_all([admin, developer, viewer])
        await session.flush()

        # ── Workspace ────────────────────────────────────────────────
        ws_id = uuid.uuid4()
        workspace = Workspace(
            id=ws_id,
            name="Demo Workspace",
            slug="demo-workspace",
            description="Default workspace for development and testing",
            owner_id=admin_id,
        )
        session.add(workspace)
        await session.flush()

        # Workspace members
        session.add_all([
            WorkspaceMember(workspace_id=ws_id, user_id=admin_id, role=WorkspaceRole.OWNER),
            WorkspaceMember(workspace_id=ws_id, user_id=dev_id, role=WorkspaceRole.EDITOR),
            WorkspaceMember(workspace_id=ws_id, user_id=viewer_id, role=WorkspaceRole.VIEWER),
        ])

        # ── Connections ──────────────────────────────────────────────
        source_conn_id = uuid.uuid4()
        target_conn_id = uuid.uuid4()

        source_conn = Connection(
            id=source_conn_id,
            workspace_id=ws_id,
            name="Legacy MySQL",
            description="Source legacy MySQL database",
            db_type=DatabaseType.MYSQL,
            role=ConnectionRole.SOURCE,
            host="localhost",
            port=3306,
            database_name="legacy_db",
            username="reader",
            password_encrypted="encrypted_placeholder",
        )
        target_conn = Connection(
            id=target_conn_id,
            workspace_id=ws_id,
            name="New PostgreSQL",
            description="Target PostgreSQL database",
            db_type=DatabaseType.POSTGRESQL,
            role=ConnectionRole.TARGET,
            host="localhost",
            port=5432,
            database_name="new_db",
            username="writer",
            password_encrypted="encrypted_placeholder",
        )
        session.add_all([source_conn, target_conn])
        await session.flush()

        # ── Project ──────────────────────────────────────────────────
        project = Project(
            workspace_id=ws_id,
            name="Legacy to Modern Migration",
            description="Migrate from MySQL to PostgreSQL",
            status=ProjectStatus.ACTIVE,
            source_connection_id=source_conn_id,
            target_connection_id=target_conn_id,
        )
        session.add(project)

        # ── Templates ────────────────────────────────────────────────
        session.add_all([
            Template(
                name="MySQL to PostgreSQL - Users",
                description="Standard user table migration template",
                category="identity",
                source_db_type="mysql",
                target_db_type="postgresql",
                mapping_template={
                    "source_table": "users",
                    "target_table": "users",
                    "columns": {
                        "id": {"target": "id", "transform": "cast:uuid"},
                        "name": {"target": "full_name", "transform": "rename"},
                        "email": {"target": "email", "transform": "none"},
                        "created": {"target": "created_at", "transform": "date_format:iso"},
                    },
                },
                is_public=True,
                created_by=admin_id,
                workspace_id=ws_id,
            ),
            Template(
                name="MySQL to PostgreSQL - Orders",
                description="E-commerce order table migration",
                category="commerce",
                source_db_type="mysql",
                target_db_type="postgresql",
                mapping_template={
                    "source_table": "orders",
                    "target_table": "orders",
                    "columns": {
                        "order_id": {"target": "id", "transform": "cast:uuid"},
                        "user_id": {"target": "user_id", "transform": "cast:uuid"},
                        "total": {"target": "total_amount", "transform": "cast:decimal"},
                        "status": {"target": "status", "transform": "lookup:order_status"},
                    },
                },
                is_public=True,
                created_by=admin_id,
                workspace_id=ws_id,
            ),
        ])

        await session.commit()
        print("Seed data created successfully.")
        print(f"  Users: 3 (admin, developer, viewer)")
        print(f"  Workspace: 1 (demo-workspace)")
        print(f"  Connections: 2 (MySQL source, PostgreSQL target)")
        print(f"  Projects: 1")
        print(f"  Templates: 2")


async def main() -> None:
    """Run the seed script."""
    try:
        await seed_database()
    finally:
        await async_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
