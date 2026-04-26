"""Database connection model (source and target)."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid


class DatabaseType(enum.StrEnum):
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"
    MSSQL = "mssql"
    ORACLE = "oracle"
    SQLITE = "sqlite"
    MARIADB = "mariadb"
    MONGODB = "mongodb"


class ConnectionRole(enum.StrEnum):
    SOURCE = "source"
    TARGET = "target"
    BOTH = "both"


class Connection(UUIDMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "connections"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    db_type: Mapped[DatabaseType] = mapped_column(Enum(DatabaseType), nullable=False)
    role: Mapped[ConnectionRole] = mapped_column(
        Enum(ConnectionRole), default=ConnectionRole.SOURCE, nullable=False
    )

    # Connection details — encrypted at rest via application-level encryption
    host: Mapped[str] = mapped_column(String(512), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    database_name: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    # Optional extras
    ssl_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ssh_tunnel_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    extra_params: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Schema cache
    cached_schema: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Relationships
    workspace: Mapped[Workspace] = relationship("Workspace", back_populates="connections")  # type: ignore[name-defined]  # noqa: F821

    def __repr__(self) -> str:
        return f"<Connection {self.name} ({self.db_type.value})>"
