"""Job execution models — Job, JobRow, JobError."""

from __future__ import annotations

import enum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    import uuid
    from datetime import datetime


class JobStatus(enum.StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(enum.StrEnum):
    FULL_MIGRATION = "full_migration"
    INCREMENTAL = "incremental"
    PREVIEW = "preview"
    VALIDATION = "validation"
    ROLLBACK = "rollback"


class Job(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "jobs"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    mapping_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mappings.id"), nullable=True, index=True
    )
    initiated_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    job_type: Mapped[JobType] = mapped_column(Enum(JobType), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus), default=JobStatus.PENDING, nullable=False, index=True
    )
    celery_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Progress tracking
    total_rows: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    processed_rows: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    failed_rows: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    skipped_rows: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    # Timing
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Config and result
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    result_summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    errors: Mapped[list[JobError]] = relationship("JobError", back_populates="job", lazy="dynamic")
    rows: Mapped[list[JobRow]] = relationship("JobRow", back_populates="job", lazy="dynamic")

    @property
    def progress_percent(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return round((self.processed_rows / self.total_rows) * 100, 2)

    def __repr__(self) -> str:
        return f"<Job {self.id} [{self.status.value}] {self.progress_percent}%>"


class JobRow(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "job_rows"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, index=True
    )
    source_row_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    transformed_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    target_row_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)

    # Relationships
    job: Mapped[Job] = relationship("Job", back_populates="rows")

    def __repr__(self) -> str:
        return f"<JobRow {self.id} [{self.status}]>"


class JobErrorSeverity(enum.StrEnum):
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class JobError(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "job_errors"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, index=True
    )
    row_number: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_row_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    severity: Mapped[JobErrorSeverity] = mapped_column(
        Enum(JobErrorSeverity), default=JobErrorSeverity.ERROR, nullable=False
    )
    error_code: Mapped[str] = mapped_column(String(50), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    column_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Relationships
    job: Mapped[Job] = relationship("Job", back_populates="errors")

    def __repr__(self) -> str:
        return f"<JobError {self.error_code}: {self.error_message[:50]}>"
