"""Project model — groups mappings within a workspace."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid


class ProjectStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class Project(UUIDMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "projects"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus), default=ProjectStatus.DRAFT, nullable=False
    )
    source_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connections.id"), nullable=True
    )
    target_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connections.id"), nullable=True
    )
    settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Relationships
    workspace: Mapped[Workspace] = relationship("Workspace", back_populates="projects")  # type: ignore[name-defined]  # noqa: F821
    source_connection: Mapped[Connection] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "Connection", foreign_keys=[source_connection_id], lazy="selectin"
    )
    target_connection: Mapped[Connection] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "Connection", foreign_keys=[target_connection_id], lazy="selectin"
    )
    mappings: Mapped[list[Mapping]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "Mapping", back_populates="project", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<Project {self.name}>"
