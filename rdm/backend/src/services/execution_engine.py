"""ETL Execution Engine — core read-transform-resolve-write pipeline.

Responsibilities:
    - Read source rows (from DB connection or parsed file)
    - Apply transformation rules in order
    - Resolve foreign key references against target DB
    - Execute batch inserts/updates with per-batch transactions
    - Row-level error capture with continue-on-error or stop-on-first-error modes
    - Performance target: 1000+ rows/sec for simple mappings

Usage:
    engine = ExecutionEngine(session, job, mapping, source_conn, target_conn)
    result = await engine.execute()
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Sequence

import structlog
from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.cache.redis import get_redis
from src.errors.base import JobExecutionError, ValidationError
from src.models.job import Job, JobError, JobErrorSeverity, JobRow, JobStatus
from src.models.mapping import Mapping
from src.models.transformation import TransformationRule
from src.services.db_connector import get_target_engine
from src.ws.manager import ws_manager

logger = structlog.get_logger(__name__)


# ── Error Types ──────────────────────────────────────────────────────────


class ErrorType(str, Enum):
    VALIDATION = "VALIDATION"
    TRANSFORMATION = "TRANSFORMATION"
    FK_NOT_FOUND = "FK_NOT_FOUND"
    DUPLICATE = "DUPLICATE"
    DB_ERROR = "DB_ERROR"


# ── Config ───────────────────────────────────────────────────────────────


@dataclass
class ExecutionConfig:
    """Configuration for an execution run."""

    batch_size: int = 500
    stop_on_first_error: bool = False
    max_errors: int = 10_000
    enable_checkpoints: bool = True
    checkpoint_interval: int = 10  # every N batches
    throttle_rows_per_sec: float = 0.0  # 0 = unlimited
    dry_run: bool = False

    def __post_init__(self) -> None:
        if not (100 <= self.batch_size <= 5000):
            raise ValidationError(
                f"batch_size must be 100-5000, got {self.batch_size}",
                code="RDM-4010",
            )


# ── Result ───────────────────────────────────────────────────────────────


@dataclass
class ExecutionResult:
    """Aggregate result of an execution run."""

    total_rows: int = 0
    processed_rows: int = 0
    failed_rows: int = 0
    skipped_rows: int = 0
    elapsed_seconds: float = 0.0
    rows_per_second: float = 0.0
    errors: list[dict[str, Any]] = field(default_factory=list)
    status: str = "completed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_rows": self.total_rows,
            "processed_rows": self.processed_rows,
            "failed_rows": self.failed_rows,
            "skipped_rows": self.skipped_rows,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "rows_per_second": round(self.rows_per_second, 2),
            "error_count": len(self.errors),
            "status": self.status,
        }


# ── Row Error ────────────────────────────────────────────────────────────


@dataclass
class RowError:
    """Single row-level error."""

    row_number: int
    error_type: ErrorType
    message: str
    column_name: str | None = None
    source_value: str | None = None
    raw_data: dict[str, Any] | None = None


# ── Execution Engine ─────────────────────────────────────────────────────


class ExecutionEngine:
    """Core ETL execution engine.

    Reads source data, applies transformations, resolves FKs,
    and writes to the target database in configurable batches.
    """

    def __init__(
        self,
        session: AsyncSession,
        job: Job,
        mapping: Mapping,
        source_data: list[dict[str, Any]],
        target_connection: Any,
        *,
        config: ExecutionConfig | None = None,
        transformation_rules: list[TransformationRule] | None = None,
    ) -> None:
        self._session = session
        self._job = job
        self._mapping = mapping
        self._source_data = source_data
        self._target_conn = target_connection
        self._config = config or ExecutionConfig()
        self._rules = sorted(
            transformation_rules or [],
            key=lambda r: r.order,
        )
        self._errors: list[RowError] = []
        self._cancelled = False
        self._paused = False
        self._result = ExecutionResult()
        self._fk_cache: dict[str, dict[str, Any]] = {}

    # ── Public API ───────────────────────────────────────────────────

    async def execute(self) -> ExecutionResult:
        """Run the full ETL pipeline. Returns aggregate result."""
        start = time.monotonic()
        self._result.total_rows = len(self._source_data)

        await self._update_job_status(JobStatus.RUNNING)
        await self._update_job_field("total_rows", self._result.total_rows)
        await self._update_job_field("started_at", datetime.now(timezone.utc))

        try:
            batches = self._make_batches(self._source_data, self._config.batch_size)
            for batch_idx, batch in enumerate(batches):
                if self._cancelled:
                    self._result.status = "cancelled"
                    break

                while self._paused:
                    # Busy-wait replaced by checkpoint; caller should use cancel
                    import asyncio
                    await asyncio.sleep(0.5)
                    if self._cancelled:
                        break

                await self._process_batch(batch, batch_idx)

                # Checkpoint
                if (
                    self._config.enable_checkpoints
                    and (batch_idx + 1) % self._config.checkpoint_interval == 0
                ):
                    await self._save_checkpoint(batch_idx)

                # Stop on max errors
                if len(self._errors) >= self._config.max_errors:
                    logger.warning(
                        "max_errors_reached",
                        job_id=str(self._job.id),
                        error_count=len(self._errors),
                    )
                    self._result.status = "failed"
                    break

                # Progress broadcast
                await self._broadcast_progress()

        except Exception as exc:
            self._result.status = "failed"
            await self._update_job_field("error_message", str(exc))
            logger.error(
                "execution_failed",
                job_id=str(self._job.id),
                error=str(exc),
            )
            raise JobExecutionError(
                f"Execution failed: {exc}",
                detail={"job_id": str(self._job.id)},
            ) from exc
        finally:
            elapsed = time.monotonic() - start
            self._result.elapsed_seconds = elapsed
            if elapsed > 0:
                self._result.rows_per_second = self._result.processed_rows / elapsed
            self._result.failed_rows = len(self._errors)
            self._result.errors = [
                {
                    "row_number": e.row_number,
                    "error_type": e.error_type.value,
                    "message": e.message,
                    "column_name": e.column_name,
                }
                for e in self._errors[:100]  # cap in summary
            ]

            # Persist errors to DB
            await self._persist_errors()

            final_status = (
                JobStatus.CANCELLED if self._cancelled
                else JobStatus.FAILED if self._result.status == "failed"
                else JobStatus.COMPLETED
            )
            await self._finalize_job(final_status)

        return self._result

    def cancel(self) -> None:
        """Signal cancellation — engine stops after current batch."""
        self._cancelled = True

    def pause(self) -> None:
        """Signal pause — engine pauses after current batch."""
        self._paused = True

    def resume(self) -> None:
        """Resume a paused engine."""
        self._paused = False

    # ── Batch Processing ─────────────────────────────────────────────

    async def _process_batch(
        self, batch: list[dict[str, Any]], batch_idx: int
    ) -> None:
        """Process a single batch with its own transaction."""
        target_engine = await get_target_engine(self._target_conn)

        transformed_rows: list[dict[str, Any]] = []
        for row_offset, row in enumerate(batch):
            row_num = batch_idx * self._config.batch_size + row_offset + 1

            # Apply transformations
            try:
                transformed = await self._apply_transforms(row)
            except Exception as exc:
                self._record_error(
                    row_num, ErrorType.TRANSFORMATION, str(exc), raw_data=row
                )
                if self._config.stop_on_first_error:
                    self._result.status = "failed"
                    return
                continue

            # Resolve foreign keys
            try:
                resolved = await self._resolve_fks(transformed)
            except Exception as exc:
                self._record_error(
                    row_num, ErrorType.FK_NOT_FOUND, str(exc), raw_data=row
                )
                if self._config.stop_on_first_error:
                    self._result.status = "failed"
                    return
                continue

            transformed_rows.append(resolved)

        if not transformed_rows or self._config.dry_run:
            self._result.processed_rows += len(transformed_rows)
            await self._update_job_field(
                "processed_rows", self._result.processed_rows
            )
            return

        # Insert batch in a transaction
        try:
            async with target_engine.begin() as conn:
                target_table = self._mapping.target_table
                # Use parameterized insert via text
                if transformed_rows:
                    columns = list(transformed_rows[0].keys())
                    placeholders = ", ".join(f":{col}" for col in columns)
                    col_names = ", ".join(columns)
                    stmt = text(
                        f"INSERT INTO {target_table} ({col_names}) "
                        f"VALUES ({placeholders})"
                    )
                    await conn.execute(stmt, transformed_rows)

            self._result.processed_rows += len(transformed_rows)
            await self._update_job_field(
                "processed_rows", self._result.processed_rows
            )

        except Exception as exc:
            error_str = str(exc)
            if "duplicate" in error_str.lower() or "unique" in error_str.lower():
                error_type = ErrorType.DUPLICATE
            else:
                error_type = ErrorType.DB_ERROR

            for row_offset, row in enumerate(batch):
                row_num = batch_idx * self._config.batch_size + row_offset + 1
                self._record_error(row_num, error_type, error_str, raw_data=row)

            if self._config.stop_on_first_error:
                self._result.status = "failed"

            logger.warning(
                "batch_insert_failed",
                job_id=str(self._job.id),
                batch_idx=batch_idx,
                error=error_str,
            )

    # ── Transformation ───────────────────────────────────────────────

    async def _apply_transforms(self, row: dict[str, Any]) -> dict[str, Any]:
        """Apply all transformation rules to a single row."""
        result: dict[str, Any] = {}
        column_mappings = self._mapping.column_mappings or {}

        # First apply column mappings (source_col -> target_col)
        for source_col, target_col in column_mappings.items():
            if isinstance(target_col, str):
                result[target_col] = row.get(source_col)
            elif isinstance(target_col, dict):
                result[target_col.get("target", source_col)] = row.get(source_col)

        # Then apply transformation rules in order
        for rule in self._rules:
            source_val = row.get(rule.source_column)
            transformed_val = self._apply_single_transform(
                rule, source_val, row
            )
            result[rule.target_column] = transformed_val

        return result

    def _apply_single_transform(
        self,
        rule: TransformationRule,
        value: Any,
        full_row: dict[str, Any],
    ) -> Any:
        """Apply a single transformation rule to a value."""
        config = rule.config or {}
        t = rule.transform_type.value

        if t == "rename":
            return value
        elif t == "cast":
            return self._cast_value(value, config.get("target_type", "str"))
        elif t == "default_value":
            return value if value is not None else config.get("default")
        elif t == "concatenate":
            separator = config.get("separator", "")
            columns = config.get("columns", [])
            parts = [str(full_row.get(c, "")) for c in columns]
            return separator.join(parts)
        elif t == "split":
            separator = config.get("separator", ",")
            index = config.get("index", 0)
            if value and isinstance(value, str):
                parts = value.split(separator)
                return parts[index] if index < len(parts) else None
            return None
        elif t == "regex_replace":
            import re
            pattern = config.get("pattern", "")
            replacement = config.get("replacement", "")
            if value and isinstance(value, str):
                return re.sub(pattern, replacement, value)
            return value
        elif t == "date_format":
            from datetime import datetime as dt
            input_fmt = config.get("input_format", "%Y-%m-%d")
            output_fmt = config.get("output_format", "%Y-%m-%d")
            if value and isinstance(value, str):
                parsed = dt.strptime(value, input_fmt)
                return parsed.strftime(output_fmt)
            return value
        elif t == "null_handling":
            strategy = config.get("strategy", "default")
            if value is None:
                if strategy == "default":
                    return config.get("default_value")
                elif strategy == "skip":
                    return None
                elif strategy == "empty_string":
                    return ""
            return value
        elif t == "conditional":
            condition = config.get("condition", {})
            field_name = condition.get("field", rule.source_column)
            operator = condition.get("operator", "eq")
            compare_val = condition.get("value")
            actual_val = full_row.get(field_name)
            if self._eval_condition(actual_val, operator, compare_val):
                return config.get("then_value", value)
            return config.get("else_value", value)
        elif t == "expression":
            # Safe expression evaluation (no exec/eval of user code)
            expr = config.get("expression", "")
            return self._eval_expression(expr, full_row)
        elif t == "lookup":
            return value  # FK resolution handles lookups
        else:
            return value

    @staticmethod
    def _cast_value(value: Any, target_type: str) -> Any:
        """Cast a value to the target type."""
        if value is None:
            return None
        try:
            if target_type in ("int", "integer"):
                return int(value)
            elif target_type in ("float", "decimal", "numeric"):
                return float(value)
            elif target_type in ("str", "string", "text", "varchar"):
                return str(value)
            elif target_type in ("bool", "boolean"):
                if isinstance(value, str):
                    return value.lower() in ("true", "1", "yes", "t")
                return bool(value)
            return value
        except (ValueError, TypeError):
            return value

    @staticmethod
    def _eval_condition(actual: Any, operator: str, expected: Any) -> bool:
        """Evaluate a simple condition."""
        if operator == "eq":
            return actual == expected
        elif operator == "ne":
            return actual != expected
        elif operator == "gt":
            return actual is not None and actual > expected
        elif operator == "lt":
            return actual is not None and actual < expected
        elif operator == "gte":
            return actual is not None and actual >= expected
        elif operator == "lte":
            return actual is not None and actual <= expected
        elif operator == "in":
            return actual in (expected or [])
        elif operator == "is_null":
            return actual is None
        elif operator == "is_not_null":
            return actual is not None
        return False

    @staticmethod
    def _eval_expression(expr: str, row: dict[str, Any]) -> Any:
        """Evaluate a safe expression (template-based, no exec)."""
        # Simple template: "{first_name} {last_name}"
        try:
            return expr.format(**row)
        except (KeyError, IndexError, ValueError):
            return expr

    # ── FK Resolution ────────────────────────────────────────────────

    async def _resolve_fks(self, row: dict[str, Any]) -> dict[str, Any]:
        """Resolve foreign key references using target DB lookups.

        FK mappings are defined in mapping.column_mappings with structure:
        { "source_col": { "target": "target_col", "fk": { "table": "...", "lookup_col": "...", "return_col": "id" } } }
        """
        column_mappings = self._mapping.column_mappings or {}
        for source_col, mapping_config in column_mappings.items():
            if not isinstance(mapping_config, dict):
                continue
            fk_config = mapping_config.get("fk")
            if not fk_config:
                continue

            target_col = mapping_config.get("target", source_col)
            lookup_table = fk_config["table"]
            lookup_col = fk_config["lookup_col"]
            return_col = fk_config.get("return_col", "id")
            lookup_value = row.get(target_col)

            if lookup_value is None:
                continue

            # Check cache
            cache_key = f"{lookup_table}.{lookup_col}={lookup_value}"
            if cache_key in self._fk_cache:
                row[target_col] = self._fk_cache[cache_key]
                continue

            # Query target DB
            target_engine = await get_target_engine(self._target_conn)
            async with target_engine.connect() as conn:
                stmt = text(
                    f"SELECT {return_col} FROM {lookup_table} "
                    f"WHERE {lookup_col} = :val LIMIT 1"
                )
                result = await conn.execute(stmt, {"val": lookup_value})
                fk_row = result.fetchone()

            if fk_row is None:
                raise ValueError(
                    f"FK not found: {lookup_table}.{lookup_col}={lookup_value}"
                )

            resolved_value = fk_row[0]
            self._fk_cache[cache_key] = resolved_value
            row[target_col] = resolved_value

        return row

    # ── Error Management ─────────────────────────────────────────────

    def _record_error(
        self,
        row_number: int,
        error_type: ErrorType,
        message: str,
        *,
        column_name: str | None = None,
        source_value: str | None = None,
        raw_data: dict[str, Any] | None = None,
    ) -> None:
        """Record a row-level error."""
        self._errors.append(
            RowError(
                row_number=row_number,
                error_type=error_type,
                message=message,
                column_name=column_name,
                source_value=source_value,
                raw_data=raw_data,
            )
        )

    async def _persist_errors(self) -> None:
        """Bulk-insert captured errors into the job_errors table."""
        if not self._errors:
            return

        error_records = [
            JobError(
                job_id=self._job.id,
                row_number=e.row_number,
                severity=JobErrorSeverity.ERROR,
                error_code=e.error_type.value,
                error_message=e.message[:2000],
                column_name=e.column_name,
                source_value=str(e.source_value)[:500] if e.source_value else None,
                context=e.raw_data,
            )
            for e in self._errors
        ]

        self._session.add_all(error_records)
        await self._session.flush()

        logger.info(
            "errors_persisted",
            job_id=str(self._job.id),
            error_count=len(error_records),
        )

    # ── Job State Management ─────────────────────────────────────────

    async def _update_job_status(self, status: JobStatus) -> None:
        """Update the job status in the database."""
        self._job.status = status
        await self._session.flush()

    async def _update_job_field(self, field_name: str, value: Any) -> None:
        """Update a single field on the job record."""
        setattr(self._job, field_name, value)
        await self._session.flush()

    async def _finalize_job(self, status: JobStatus) -> None:
        """Set final job state and result summary."""
        self._job.status = status
        self._job.completed_at = datetime.now(timezone.utc)
        self._job.processed_rows = self._result.processed_rows
        self._job.failed_rows = self._result.failed_rows
        self._job.result_summary = self._result.to_dict()
        await self._session.flush()

        logger.info(
            "job_finalized",
            job_id=str(self._job.id),
            status=status.value,
            processed=self._result.processed_rows,
            failed=self._result.failed_rows,
            rps=round(self._result.rows_per_second, 1),
        )

    # ── Checkpoint ───────────────────────────────────────────────────

    async def _save_checkpoint(self, batch_idx: int) -> None:
        """Save a checkpoint to Redis."""
        try:
            redis = await get_redis()
            checkpoint_data = {
                "job_id": str(self._job.id),
                "batch_idx": batch_idx,
                "processed_rows": self._result.processed_rows,
                "failed_rows": len(self._errors),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            import json
            await redis.set(
                f"rdm:checkpoint:{self._job.id}",
                json.dumps(checkpoint_data),
                ex=86400,  # 24h TTL
            )
        except Exception as exc:
            logger.warning(
                "checkpoint_save_failed",
                job_id=str(self._job.id),
                error=str(exc),
            )

    # ── Progress Broadcasting ────────────────────────────────────────

    async def _broadcast_progress(self) -> None:
        """Broadcast current progress via WebSocket."""
        try:
            channel = f"job:{self._job.id}"
            await ws_manager.broadcast(channel, {
                "event": "progress",
                "job_id": str(self._job.id),
                "processed_rows": self._result.processed_rows,
                "total_rows": self._result.total_rows,
                "failed_rows": len(self._errors),
                "progress_percent": round(
                    (self._result.processed_rows / max(self._result.total_rows, 1))
                    * 100,
                    2,
                ),
                "rows_per_second": round(self._result.rows_per_second, 1),
            })
        except Exception:
            pass  # Non-critical — don't fail execution for WS errors

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _make_batches(
        data: list[dict[str, Any]], batch_size: int
    ) -> list[list[dict[str, Any]]]:
        """Split data into batches of the given size."""
        return [
            data[i : i + batch_size] for i in range(0, len(data), batch_size)
        ]
