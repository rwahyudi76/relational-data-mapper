"""Mapping and MappingVersion models."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid


class MappingStatus(enum.StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


class Mapping(UUIDMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "mappings"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_table: Mapped[str] = mapped_column(String(512), nullable=False)
    target_table: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[MappingStatus] = mapped_column(
        Enum(MappingStatus), default=MappingStatus.DRAFT, nullable=False
    )
    column_mappings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Relationships
    project: Mapped[Project] = relationship("Project", back_populates="mappings")  # type: ignore[name-defined]  # noqa: F821
    versions: Mapped[list[MappingVersion]] = relationship(
        "MappingVersion", back_populates="mapping", lazy="selectin"
    )
    transformation_rules: Mapped[list[TransformationRule]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "TransformationRule", back_populates="mapping", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<Mapping {self.source_table} -> {self.target_table}>"


class MappingVersion(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "mapping_versions"

    mapping_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mappings.id"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    column_mappings: Mapped[dict] = mapped_column(JSONB, nullable=False)
    change_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )

    # Relationships
    mapping: Mapped[Mapping] = relationship("Mapping", back_populates="versions")
    author: Mapped[User] = relationship("User", lazy="selectin")  # type: ignore[name-defined]  # noqa: F821

    def __repr__(self) -> str:
        return f"<MappingVersion {self.mapping_id} v{self.version_number}>"
