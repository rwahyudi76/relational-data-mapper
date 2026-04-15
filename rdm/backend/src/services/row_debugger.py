"""Sample Row Debugger — traces a single row through the full pipeline.

Pick any source row and see step-by-step what happens:
raw data -> column mapping -> transformation -> FK resolution -> final SQL.

Usage:
    debugger = RowDebugger(mapping, transformation_rules)
    trace = await debugger.debug_row(row_data, row_number=42)
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import structlog

from src.models.mapping import Mapping
from src.models.transformation import TransformationRule
from src.services.sql_generator import SQLDialect, SQLPreviewGenerator, StatementType

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class PipelineStep(str, Enum):
    RAW_INPUT = "raw_input"
    COLUMN_MAPPING = "column_mapping"
    TRANSFORMATION = "transformation"
    FK_RESOLUTION = "fk_resolution"
    VALIDATION = "validation"
    SQL_GENERATION = "sql_generation"


class StepStatus(str, Enum):
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class PipelineStepResult:
    """Result of a single pipeline step."""

    step: PipelineStep
    status: StepStatus
    input_data: dict[str, Any] = field(default_factory=dict)
    output_data: dict[str, Any] = field(default_factory=dict)
    changes: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: float = 0.0
    error_message: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step.value,
            "status": self.status.value,
            "input_data": self.input_data,
            "output_data": self.output_data,
            "changes": self.changes,
            "duration_ms": round(self.duration_ms, 3),
            "error_message": self.error_message,
            "notes": self.notes,
        }


@dataclass
class RowDebugTrace:
    """Complete debug trace for a single row."""

    row_number: int
    steps: list[PipelineStepResult] = field(default_factory=list)
    final_sql: str | None = None
    success: bool = True
    total_duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_number": self.row_number,
            "steps": [s.to_dict() for s in self.steps],
            "final_sql": self.final_sql,
            "success": self.success,
            "total_duration_ms": round(self.total_duration_ms, 3),
        }


# ── Row Debugger ──────────────────────────────────────────────────────────


class RowDebugger:
    """Traces a single source row through the entire ETL pipeline."""

    def __init__(
        self,
        mapping: Mapping,
        transformation_rules: list[TransformationRule] | None = None,
        *,
        fk_lookup: dict[str, dict[str, Any]] | None = None,
        target_schema: dict[str, Any] | None = None,
        dialect: SQLDialect = SQLDialect.POSTGRESQL,
    ) -> None:
        self._mapping = mapping
        self._rules = sorted(
            transformation_rules or [],
            key=lambda r: r.order,
        )
        self._fk_lookup = fk_lookup or {}
        self._target_schema = target_schema or {}
        self._dialect = dialect
        self._column_mappings: dict[str, Any] = mapping.column_mappings or {}

    async def debug_row(
        self,
        row_data: dict[str, Any],
        row_number: int = 0,
    ) -> RowDebugTrace:
        """Trace a single row through all pipeline steps."""
        start = time.monotonic()
        trace = RowDebugTrace(row_number=row_number)

        current_data = dict(row_data)

        # Step 1: Raw input
        step1 = PipelineStepResult(
            step=PipelineStep.RAW_INPUT,
            status=StepStatus.SUCCESS,
            input_data={},
            output_data=dict(current_data),
            notes=[f"Source row has {len(current_data)} columns"],
        )
        trace.steps.append(step1)

        # Step 2: Column mapping
        step2_start = time.monotonic()
        step2, mapped_data = self._step_column_mapping(current_data)
        step2.duration_ms = (time.monotonic() - step2_start) * 1000
        trace.steps.append(step2)

        if step2.status == StepStatus.ERROR:
            trace.success = False
            trace.total_duration_ms = (time.monotonic() - start) * 1000
            return trace

        current_data = mapped_data

        # Step 3: Transformation
        step3_start = time.monotonic()
        step3, transformed_data = self._step_transformation(current_data)
        step3.duration_ms = (time.monotonic() - step3_start) * 1000
        trace.steps.append(step3)

        if step3.status == StepStatus.ERROR:
            trace.success = False
            trace.total_duration_ms = (time.monotonic() - start) * 1000
            return trace

        current_data = transformed_data

        # Step 4: FK resolution
        step4_start = time.monotonic()
        step4, resolved_data = self._step_fk_resolution(current_data)
        step4.duration_ms = (time.monotonic() - step4_start) * 1000
        trace.steps.append(step4)

        current_data = resolved_data

        # Step 5: Validation
        step5_start = time.monotonic()
        step5 = self._step_validation(current_data)
        step5.duration_ms = (time.monotonic() - step5_start) * 1000
        trace.steps.append(step5)

        if step5.status == StepStatus.ERROR:
            trace.success = False

        # Step 6: SQL generation
        step6_start = time.monotonic()
        step6, sql = self._step_sql_generation(current_data)
        step6.duration_ms = (time.monotonic() - step6_start) * 1000
        trace.steps.append(step6)
        trace.final_sql = sql

        trace.total_duration_ms = (time.monotonic() - start) * 1000
        return trace

    def _step_column_mapping(
        self, row: dict[str, Any]
    ) -> tuple[PipelineStepResult, dict[str, Any]]:
        """Apply column mappings and track changes."""
        step = PipelineStepResult(
            step=PipelineStep.COLUMN_MAPPING,
            status=StepStatus.SUCCESS,
            input_data=dict(row),
        )

        mapped: dict[str, Any] = {}
        changes: list[dict[str, Any]] = []

        try:
            for target_col, config in self._column_mappings.items():
                source_col = ""
                default = None

                if isinstance(config, str):
                    source_col = config
                elif isinstance(config, dict):
                    source_col = config.get("source_column", "")
                    default = config.get("default_value")

                original = row.get(source_col)
                value = original if original is not None else default
                mapped[target_col] = value

                change: dict[str, Any] = {
                    "target_column": target_col,
                    "source_column": source_col,
                    "value": value,
                }
                if original is None and default is not None:
                    change["used_default"] = True
                    step.notes.append(
                        f"Column '{target_col}': used default '{default}'"
                    )
                changes.append(change)

            step.output_data = dict(mapped)
            step.changes = changes

            # Check for unmapped source columns
            mapped_sources = set()
            for config in self._column_mappings.values():
                if isinstance(config, str):
                    mapped_sources.add(config)
                elif isinstance(config, dict):
                    mapped_sources.add(config.get("source_column", ""))
            unmapped = set(row.keys()) - mapped_sources
            if unmapped:
                step.notes.append(
                    f"Unmapped source columns: {', '.join(sorted(unmapped))}"
                )

        except Exception as exc:
            step.status = StepStatus.ERROR
            step.error_message = str(exc)

        return step, mapped

    def _step_transformation(
        self, row: dict[str, Any]
    ) -> tuple[PipelineStepResult, dict[str, Any]]:
        """Apply transformation rules and track each change."""
        step = PipelineStepResult(
            step=PipelineStep.TRANSFORMATION,
            status=StepStatus.SUCCESS,
            input_data=dict(row),
        )

        result = dict(row)
        changes: list[dict[str, Any]] = []

        if not self._rules:
            step.notes.append("No transformation rules configured")
            step.output_data = result
            return step, result

        for rule in self._rules:
            target_col = getattr(rule, "target_column", None)
            if not target_col or target_col not in result:
                continue

            before = result[target_col]
            try:
                after = self._apply_rule(rule, before)
                result[target_col] = after

                if before != after:
                    rule_type = getattr(rule, "rule_type", "unknown")
                    changes.append({
                        "column": target_col,
                        "rule": rule_type,
                        "before": before,
                        "after": after,
                    })
                    step.notes.append(
                        f"'{target_col}': {rule_type} "
                        f"'{before}' -> '{after}'"
                    )
            except Exception as exc:
                step.status = StepStatus.WARNING
                changes.append({
                    "column": target_col,
                    "rule": getattr(rule, "rule_type", "unknown"),
                    "before": before,
                    "error": str(exc),
                })
                step.notes.append(
                    f"'{target_col}': transformation failed: {exc}"
                )

        step.output_data = result
        step.changes = changes
        return step, result

    def _step_fk_resolution(
        self, row: dict[str, Any]
    ) -> tuple[PipelineStepResult, dict[str, Any]]:
        """Resolve foreign key references."""
        step = PipelineStepResult(
            step=PipelineStep.FK_RESOLUTION,
            status=StepStatus.SUCCESS,
            input_data=dict(row),
        )

        result = dict(row)
        changes: list[dict[str, Any]] = []

        if not self._fk_lookup:
            step.status = StepStatus.SKIPPED
            step.notes.append("No FK lookups configured")
            step.output_data = result
            return step, result

        for col, lookup_table in self._fk_lookup.items():
            if col not in result:
                continue

            original = result[col]
            resolved = lookup_table.get(str(original))

            if resolved is not None:
                result[col] = resolved
                changes.append({
                    "column": col,
                    "original": original,
                    "resolved": resolved,
                })
                step.notes.append(
                    f"'{col}': resolved '{original}' -> '{resolved}'"
                )
            else:
                step.status = StepStatus.WARNING
                step.notes.append(
                    f"'{col}': FK value '{original}' not found in lookup"
                )
                changes.append({
                    "column": col,
                    "original": original,
                    "resolved": None,
                    "error": "FK not found",
                })

        step.output_data = result
        step.changes = changes
        return step, result

    def _step_validation(self, row: dict[str, Any]) -> PipelineStepResult:
        """Validate the row against target schema constraints."""
        step = PipelineStepResult(
            step=PipelineStep.VALIDATION,
            status=StepStatus.SUCCESS,
            input_data=dict(row),
            output_data=dict(row),
        )

        if not self._target_schema:
            step.status = StepStatus.SKIPPED
            step.notes.append("No target schema available for validation")
            return step

        columns = self._target_schema.get("columns", {})
        issues: list[str] = []

        for col, constraints in columns.items():
            value = row.get(col)

            # NOT NULL check
            if constraints.get("nullable") is False and value is None:
                issues.append(f"'{col}': NULL value violates NOT NULL constraint")

            # Type check
            if value is not None and "type" in constraints:
                expected = constraints["type"]
                if not self._is_type_ok(value, expected):
                    issues.append(
                        f"'{col}': value '{value}' incompatible with type '{expected}'"
                    )

            # Length check
            if (
                value is not None
                and isinstance(value, str)
                and "max_length" in constraints
            ):
                if len(value) > constraints["max_length"]:
                    issues.append(
                        f"'{col}': value length {len(value)} exceeds "
                        f"max {constraints['max_length']}"
                    )

        if issues:
            step.status = StepStatus.ERROR
            step.notes = issues
            step.error_message = f"{len(issues)} validation issue(s) found"

        return step

    def _step_sql_generation(
        self, row: dict[str, Any]
    ) -> tuple[PipelineStepResult, str | None]:
        """Generate the final SQL statement."""
        step = PipelineStepResult(
            step=PipelineStep.SQL_GENERATION,
            status=StepStatus.SUCCESS,
            input_data=dict(row),
        )

        try:
            target_table = self._mapping.target_table
            q = '`' if self._dialect == SQLDialect.MYSQL else '"'
            cols = ", ".join(f"{q}{c}{q}" for c in row)
            vals = ", ".join(self._format_value(v) for v in row.values())
            sql = f"INSERT INTO {q}{target_table}{q} ({cols}) VALUES ({vals});"

            step.output_data = {"sql": sql}
            step.notes.append(f"Generated INSERT for table '{target_table}'")
            return step, sql

        except Exception as exc:
            step.status = StepStatus.ERROR
            step.error_message = str(exc)
            return step, None

    def _apply_rule(self, rule: TransformationRule, value: Any) -> Any:
        """Apply a single transformation rule."""
        rule_type = getattr(rule, "rule_type", "")
        config = getattr(rule, "config", {}) or {}

        if rule_type == "uppercase":
            return str(value).upper() if value is not None else None
        elif rule_type == "lowercase":
            return str(value).lower() if value is not None else None
        elif rule_type == "trim":
            return str(value).strip() if value is not None else None
        elif rule_type == "replace":
            return (
                str(value).replace(config.get("old", ""), config.get("new", ""))
                if value is not None
                else None
            )
        elif rule_type == "cast_int":
            return int(value) if value is not None else None
        elif rule_type == "cast_float":
            return float(value) if value is not None else None
        elif rule_type == "default":
            return value if value is not None else config.get("value")
        return value

    @staticmethod
    def _is_type_ok(value: Any, expected: str) -> bool:
        """Quick type compatibility check."""
        t = expected.lower()
        if t in ("integer", "int", "bigint"):
            try:
                int(value)
                return True
            except (ValueError, TypeError):
                return False
        if t in ("float", "double", "decimal", "numeric"):
            try:
                float(value)
                return True
            except (ValueError, TypeError):
                return False
        return True

    @staticmethod
    def _format_value(value: Any) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        escaped = str(value).replace("'", "''")
        return f"'{escaped}'"
