"""Transformation rules and pipelines."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid


class TransformationType(enum.StrEnum):
    RENAME = "rename"
    CAST = "cast"
    DEFAULT_VALUE = "default_value"
    CONCATENATE = "concatenate"
    SPLIT = "split"
    LOOKUP = "lookup"
    EXPRESSION = "expression"
    CUSTOM_FUNCTION = "custom_function"
    REGEX_REPLACE = "regex_replace"
    DATE_FORMAT = "date_format"
    NULL_HANDLING = "null_handling"
    CONDITIONAL = "conditional"


class TransformationRule(UUIDMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "transformation_rules"

    mapping_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mappings.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_column: Mapped[str] = mapped_column(String(255), nullable=False)
    target_column: Mapped[str] = mapped_column(String(255), nullable=False)
    transform_type: Mapped[TransformationType] = mapped_column(
        Enum(TransformationType), nullable=False
    )
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Relationships
    mapping: Mapped[Mapping] = relationship("Mapping", back_populates="transformation_rules")  # type: ignore[name-defined]  # noqa: F821

    def __repr__(self) -> str:
        return f"<TransformationRule {self.name} ({self.transform_type.value})>"


class PipelineStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class TransformationPipeline(UUIDMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "transformation_pipelines"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[PipelineStatus] = mapped_column(
        Enum(PipelineStatus), default=PipelineStatus.DRAFT, nullable=False
    )
    steps: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    schedule_cron: Mapped[str | None] = mapped_column(String(100), nullable=True)

    def __repr__(self) -> str:
        return f"<TransformationPipeline {self.name}>"
