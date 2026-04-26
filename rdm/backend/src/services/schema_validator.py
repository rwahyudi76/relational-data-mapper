"""Schema Validation Preview — validates source data against target schema.

Checks: NOT NULL violations, type overflows, CHECK constraint violations,
ENUM mismatches, and more. Returns violation counts per column.

Usage:
    validator = SchemaValidator(target_schema)
    report = await validator.validate(source_data, column_mappings)
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class ViolationType(StrEnum):
    NOT_NULL = "not_null"
    TYPE_OVERFLOW = "type_overflow"
    TYPE_MISMATCH = "type_mismatch"
    LENGTH_OVERFLOW = "length_overflow"
    CHECK_VIOLATION = "check_violation"
    ENUM_MISMATCH = "enum_mismatch"
    PRECISION_OVERFLOW = "precision_overflow"
    RANGE_OVERFLOW = "range_overflow"


@dataclass
class ColumnViolation:
    """Violation summary for a single column."""

    column: str
    violation_type: ViolationType
    count: int = 0
    sample_values: list[Any] = field(default_factory=list)
    sample_row_numbers: list[int] = field(default_factory=list)
    constraint_detail: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "violation_type": self.violation_type.value,
            "count": self.count,
            "sample_values": [str(v) for v in self.sample_values[:5]],
            "sample_row_numbers": self.sample_row_numbers[:10],
            "constraint_detail": self.constraint_detail,
            "suggestion": self.suggestion,
        }


@dataclass
class SchemaValidationReport:
    """Aggregate validation report."""

    violations: list[ColumnViolation] = field(default_factory=list)
    total_violations: int = 0
    rows_with_violations: int = 0
    total_rows_checked: int = 0
    columns_checked: int = 0
    pass_rate: float = 100.0
    validation_time_ms: float = 0.0
    column_summary: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "violations": [v.to_dict() for v in self.violations],
            "total_violations": self.total_violations,
            "rows_with_violations": self.rows_with_violations,
            "total_rows_checked": self.total_rows_checked,
            "columns_checked": self.columns_checked,
            "pass_rate": round(self.pass_rate, 2),
            "validation_time_ms": round(self.validation_time_ms, 2),
            "column_summary": self.column_summary,
        }


# ── Schema Validator ──────────────────────────────────────────────────────


class SchemaValidator:
    """Validates source data against target schema constraints."""

    # SQL integer type ranges
    _INT_RANGES: dict[str, tuple[int, int]] = {
        "smallint": (-32768, 32767),
        "integer": (-2147483648, 2147483647),
        "int": (-2147483648, 2147483647),
        "bigint": (-9223372036854775808, 9223372036854775807),
        "tinyint": (0, 255),
    }

    def __init__(
        self,
        target_schema: dict[str, Any],
    ) -> None:
        self._schema = target_schema
        self._columns: dict[str, dict[str, Any]] = target_schema.get("columns", {})

    async def validate(
        self,
        source_data: list[dict[str, Any]],
        column_mappings: dict[str, Any],
    ) -> SchemaValidationReport:
        """Validate all source data against target schema."""
        start = time.monotonic()
        report = SchemaValidationReport(
            total_rows_checked=len(source_data),
            columns_checked=len(self._columns),
        )

        # Track violations per column and type
        violation_tracker: dict[str, dict[str, ColumnViolation]] = {}
        rows_with_issues: set[int] = set()

        for idx, row in enumerate(source_data):
            mapped = self._apply_column_mappings(row, column_mappings)

            for col, constraints in self._columns.items():
                value = mapped.get(col)
                violations = self._check_column(col, value, constraints, idx)

                for v in violations:
                    rows_with_issues.add(idx)
                    key = f"{col}:{v.violation_type.value}"

                    if key not in violation_tracker.setdefault(col, {}):
                        violation_tracker[col][key] = v
                    else:
                        existing = violation_tracker[col][key]
                        existing.count += 1
                        if len(existing.sample_values) < 5:
                            existing.sample_values.append(value)
                        if len(existing.sample_row_numbers) < 10:
                            existing.sample_row_numbers.append(idx)

        # Flatten violations
        for col, col_violations in violation_tracker.items():
            for v in col_violations.values():
                report.violations.append(v)
                report.total_violations += v.count

            # Column summary
            report.column_summary[col] = {
                v.violation_type.value: v.count
                for v in col_violations.values()
            }

        report.rows_with_violations = len(rows_with_issues)
        if report.total_rows_checked > 0:
            report.pass_rate = (
                (report.total_rows_checked - report.rows_with_violations)
                / report.total_rows_checked
                * 100
            )

        report.validation_time_ms = (time.monotonic() - start) * 1000
        return report

    def _check_column(
        self,
        column: str,
        value: Any,
        constraints: dict[str, Any],
        row_number: int,
    ) -> list[ColumnViolation]:
        """Check a single value against all constraints for its column."""
        violations: list[ColumnViolation] = []

        # NOT NULL check
        if constraints.get("nullable") is False and value is None:
            violations.append(
                ColumnViolation(
                    column=column,
                    violation_type=ViolationType.NOT_NULL,
                    count=1,
                    sample_values=[None],
                    sample_row_numbers=[row_number],
                    constraint_detail="Column does not allow NULL values",
                    suggestion=f"Add a default value or transformation for '{column}'",
                )
            )
            return violations  # No point checking other constraints for NULL

        if value is None:
            return violations

        # Type mismatch check
        col_type = constraints.get("type", "").lower()
        if col_type and not self._is_type_compatible(value, col_type):
            violations.append(
                ColumnViolation(
                    column=column,
                    violation_type=ViolationType.TYPE_MISMATCH,
                    count=1,
                    sample_values=[value],
                    sample_row_numbers=[row_number],
                    constraint_detail=f"Expected type: {col_type}",
                    suggestion=f"Add a type cast transformation for '{column}' to '{col_type}'",
                )
            )

        # Length overflow check
        max_length = constraints.get("max_length")
        if max_length and isinstance(value, str) and len(value) > max_length:
            violations.append(
                ColumnViolation(
                    column=column,
                    violation_type=ViolationType.LENGTH_OVERFLOW,
                    count=1,
                    sample_values=[value],
                    sample_row_numbers=[row_number],
                    constraint_detail=f"Max length: {max_length}, actual: {len(value)}",
                    suggestion=f"Add a truncate transformation for '{column}' with max_length={max_length}",
                )
            )

        # Integer range overflow check
        if col_type in self._INT_RANGES:
            min_val, max_val = self._INT_RANGES[col_type]
            try:
                int_val = int(value)
                if int_val < min_val or int_val > max_val:
                    violations.append(
                        ColumnViolation(
                            column=column,
                            violation_type=ViolationType.RANGE_OVERFLOW,
                            count=1,
                            sample_values=[value],
                            sample_row_numbers=[row_number],
                            constraint_detail=f"Range: [{min_val}, {max_val}], value: {int_val}",
                            suggestion=f"Use a larger integer type or clamp values for '{column}'",
                        )
                    )
            except (ValueError, TypeError):
                pass

        # Precision overflow check for decimal types
        precision = constraints.get("precision")
        scale = constraints.get("scale")
        if precision and scale and col_type in ("decimal", "numeric"):
            try:
                str_val = str(value)
                if "." in str_val:
                    integer_part, decimal_part = str_val.split(".", 1)
                    if len(integer_part.lstrip("-")) > (precision - scale):
                        violations.append(
                            ColumnViolation(
                                column=column,
                                violation_type=ViolationType.PRECISION_OVERFLOW,
                                count=1,
                                sample_values=[value],
                                sample_row_numbers=[row_number],
                                constraint_detail=f"Precision({precision},{scale}), value has {len(integer_part)} integer digits",
                                suggestion=f"Round or truncate decimal values for '{column}'",
                            )
                        )
            except (ValueError, TypeError):
                pass

        # ENUM check
        enum_values = constraints.get("enum_values")
        if enum_values and str(value) not in enum_values:
            violations.append(
                ColumnViolation(
                    column=column,
                    violation_type=ViolationType.ENUM_MISMATCH,
                    count=1,
                    sample_values=[value],
                    sample_row_numbers=[row_number],
                    constraint_detail=f"Allowed: {enum_values}",
                    suggestion=f"Map '{value}' to one of: {', '.join(enum_values)}",
                )
            )

        # CHECK constraint (simple expression evaluation)
        check_expr = constraints.get("check")
        if check_expr and not self._evaluate_check(value, check_expr):
            violations.append(
                ColumnViolation(
                    column=column,
                    violation_type=ViolationType.CHECK_VIOLATION,
                    count=1,
                    sample_values=[value],
                    sample_row_numbers=[row_number],
                    constraint_detail=f"CHECK: {check_expr}",
                    suggestion=f"Add a transformation to ensure '{column}' satisfies: {check_expr}",
                )
            )

        return violations

    @staticmethod
    def _apply_column_mappings(
        row: dict[str, Any], column_mappings: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply column mappings to extract target column values."""
        mapped: dict[str, Any] = {}
        for target_col, config in column_mappings.items():
            if isinstance(config, str):
                mapped[target_col] = row.get(config)
            elif isinstance(config, dict):
                source_col = config.get("source_column", "")
                default = config.get("default_value")
                value = row.get(source_col)
                mapped[target_col] = value if value is not None else default
        return mapped

    @staticmethod
    def _is_type_compatible(value: Any, expected_type: str) -> bool:
        """Check value type compatibility."""
        t = expected_type.lower()

        if t in ("integer", "int", "bigint", "smallint", "tinyint"):
            try:
                int(value)
                return True
            except (ValueError, TypeError):
                return False

        if t in ("float", "double", "decimal", "numeric", "real"):
            try:
                float(value)
                return True
            except (ValueError, TypeError):
                return False

        if t in ("boolean", "bool"):
            return str(value).lower() in ("true", "false", "1", "0", "t", "f")

        if t in ("uuid",):
            try:
                import uuid
                uuid.UUID(str(value))
                return True
            except (ValueError, AttributeError):
                return False

        if t in ("date", "timestamp", "timestamptz", "datetime"):
            from datetime import datetime
            if isinstance(value, datetime):
                return True
            try:
                datetime.fromisoformat(str(value))
                return True
            except (ValueError, TypeError):
                return False

        # text, varchar, char — anything goes
        return True

    @staticmethod
    def _evaluate_check(value: Any, expression: str) -> bool:
        """Evaluate a simple CHECK constraint expression.

        Supports: > N, < N, >= N, <= N, BETWEEN N AND M, IN (a, b, c)
        """
        expr = expression.strip()

        # BETWEEN
        between_match = re.match(
            r"BETWEEN\s+(-?[\d.]+)\s+AND\s+(-?[\d.]+)", expr, re.IGNORECASE
        )
        if between_match:
            try:
                low = float(between_match.group(1))
                high = float(between_match.group(2))
                return low <= float(value) <= high
            except (ValueError, TypeError):
                return False

        # IN (...)
        in_match = re.match(r"IN\s*\((.+)\)", expr, re.IGNORECASE)
        if in_match:
            allowed = [v.strip().strip("'\"") for v in in_match.group(1).split(",")]
            return str(value) in allowed

        # Comparison operators
        comp_match = re.match(r"(>=|<=|>|<|=|!=)\s*(-?[\d.]+)", expr)
        if comp_match:
            op = comp_match.group(1)
            threshold = float(comp_match.group(2))
            try:
                num_val = float(value)
                op_map: dict[str, Any] = {
                    ">": lambda a, b: a > b,
                    "<": lambda a, b: a < b,
                    ">=": lambda a, b: a >= b,
                    "<=": lambda a, b: a <= b,
                    "=": lambda a, b: a == b,
                    "!=": lambda a, b: a != b,
                }
                evaluator = op_map.get(op)
                if evaluator is not None:
                    return evaluator(num_val, threshold)
            except (ValueError, TypeError):
                return False

        # Unknown expression — pass
        return True
