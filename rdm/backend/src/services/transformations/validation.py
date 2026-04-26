"""Row-level validation rules engine.

Supports:
- Required field check
- Type validation (string, integer, float, boolean, date)
- Range checks (min/max for numbers, min_length/max_length for strings)
- Regex pattern match
- Uniqueness within batch
- Configurable severity: warn vs block
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Any

import structlog
from pydantic import BaseModel, Field

from src.errors import TransformationError, ValidationError

logger = structlog.get_logger(__name__)


class Severity(StrEnum):
    WARN = "warn"
    BLOCK = "block"


class ValidationRuleType(StrEnum):
    REQUIRED = "required"
    TYPE = "type"
    RANGE = "range"
    REGEX = "regex"
    UNIQUE = "unique"
    IN_LIST = "in_list"
    CUSTOM_EXPRESSION = "custom_expression"


class ValidationResult(BaseModel):
    """Result of validating a single value."""
    valid: bool = True
    rule_name: str = ""
    field: str = ""
    message: str = ""
    severity: Severity = Severity.BLOCK
    value: Any = None


class ValidationRule(BaseModel):
    """A single validation rule definition."""
    name: str = ""
    field: str
    rule_type: ValidationRuleType
    severity: Severity = Severity.BLOCK
    config: dict[str, Any] = Field(default_factory=dict)
    message: str = ""  # Custom error message

    def validate_value(self, value: Any, row: dict[str, Any] | None = None) -> ValidationResult:
        """Validate a value against this rule. Returns ValidationResult."""
        result = ValidationResult(
            rule_name=self.name,
            field=self.field,
            severity=self.severity,
            value=value,
        )

        try:
            if self.rule_type == ValidationRuleType.REQUIRED:
                self._check_required(value)
            elif self.rule_type == ValidationRuleType.TYPE:
                self._check_type(value)
            elif self.rule_type == ValidationRuleType.RANGE:
                self._check_range(value)
            elif self.rule_type == ValidationRuleType.REGEX:
                self._check_regex(value)
            elif self.rule_type == ValidationRuleType.IN_LIST:
                self._check_in_list(value)
            elif self.rule_type == ValidationRuleType.CUSTOM_EXPRESSION:
                self._check_expression(value, row)
            else:
                raise ValidationError(f"Unknown validation rule type: {self.rule_type}")
        except (ValidationError, TransformationError) as exc:
            result.valid = False
            result.message = self.message or str(exc)

        return result

    def _check_required(self, value: Any) -> None:
        if value is None or (isinstance(value, str) and value.strip() == ""):
            raise ValidationError(f"Field '{self.field}' is required")

    def _check_type(self, value: Any) -> None:
        if value is None:
            return  # Null handling is for the REQUIRED rule
        expected = self.config.get("expected_type", "string")
        type_map: dict[str, type | tuple[type, ...]] = {
            "string": str,
            "integer": int,
            "float": (int, float),
            "number": (int, float),
            "boolean": bool,
            "date": datetime,
        }
        expected_types = type_map.get(expected)
        if expected_types is None:
            raise ValidationError(f"Unknown expected type: {expected}")

        # Attempt coercion check
        if isinstance(value, expected_types):
            return

        # Try parsing
        try:
            if expected == "integer":
                int(str(value).strip().replace(",", ""))
            elif expected in ("float", "number"):
                float(str(value).strip().replace(",", ""))
            elif expected == "boolean":
                if str(value).strip().lower() not in ("true", "false", "1", "0", "yes", "no"):
                    raise ValueError
            elif expected == "date":
                from src.services.transformations.functions import _parse_date
                _parse_date(value)
            elif expected == "string":
                str(value)
        except (ValueError, TypeError, TransformationError) as err:
            raise ValidationError(
                f"Field '{self.field}' expected type '{expected}', got '{type(value).__name__}'"
            ) from err

    def _check_range(self, value: Any) -> None:
        if value is None:
            return

        min_val = self.config.get("min")
        max_val = self.config.get("max")
        min_length = self.config.get("min_length")
        max_length = self.config.get("max_length")

        # Numeric range
        if min_val is not None or max_val is not None:
            try:
                num = float(value)
            except (TypeError, ValueError) as err:
                raise ValidationError(
                    f"Field '{self.field}' must be numeric for range check"
                ) from err
            if min_val is not None and num < float(min_val):
                raise ValidationError(
                    f"Field '{self.field}' value {num} is below minimum {min_val}"
                )
            if max_val is not None and num > float(max_val):
                raise ValidationError(
                    f"Field '{self.field}' value {num} exceeds maximum {max_val}"
                )

        # String length range
        s = str(value) if value is not None else ""
        if min_length is not None and len(s) < int(min_length):
            raise ValidationError(
                f"Field '{self.field}' length {len(s)} is below minimum {min_length}"
            )
        if max_length is not None and len(s) > int(max_length):
            raise ValidationError(
                f"Field '{self.field}' length {len(s)} exceeds maximum {max_length}"
            )

    def _check_regex(self, value: Any) -> None:
        if value is None:
            return
        pattern = self.config.get("pattern", "")
        if not pattern:
            raise ValidationError("Regex validation requires a 'pattern' in config")
        if not re.search(pattern, str(value)):
            raise ValidationError(
                f"Field '{self.field}' does not match pattern '{pattern}'"
            )

    def _check_in_list(self, value: Any) -> None:
        if value is None:
            return
        allowed = self.config.get("values", [])
        if value not in allowed and str(value) not in [str(v) for v in allowed]:
            raise ValidationError(
                f"Field '{self.field}' value '{value}' not in allowed list"
            )

    def _check_expression(self, value: Any, row: dict[str, Any] | None = None) -> None:
        from src.services.transformations.expression import evaluate_expression
        expr = self.config.get("expression", "")
        if not expr:
            raise ValidationError("Expression validation requires an 'expression' in config")
        result = evaluate_expression(expr, row=row or {})
        if not result:
            raise ValidationError(
                self.message or f"Field '{self.field}' failed expression check: {expr}"
            )


class BatchValidationResult(BaseModel):
    """Result of validating an entire batch."""
    total_rows: int = 0
    valid_rows: int = 0
    warning_rows: int = 0
    blocked_rows: int = 0
    errors: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return self.blocked_rows == 0


class ValidationRuleSet(BaseModel):
    """A set of validation rules applied to a dataset."""
    rules: list[ValidationRule] = Field(default_factory=list)
    _seen_values: dict[str, set[Any]] = {}  # For uniqueness tracking

    class Config:
        arbitrary_types_allowed = True

    def model_post_init(self, __context: Any) -> None:
        # Initialize uniqueness sets
        object.__setattr__(self, "_seen_values", {})
        for rule in self.rules:
            if rule.rule_type == ValidationRuleType.UNIQUE:
                self._seen_values[rule.field] = set()

    def validate_row(self, row: dict[str, Any]) -> list[ValidationResult]:
        """Validate a single row against all rules."""
        results: list[ValidationResult] = []
        for rule in self.rules:
            value = row.get(rule.field)

            # Special handling for uniqueness
            if rule.rule_type == ValidationRuleType.UNIQUE:
                result = self._check_unique(rule, value)
            else:
                result = rule.validate_value(value, row)

            if not result.valid:
                results.append(result)
        return results

    def _check_unique(self, rule: ValidationRule, value: Any) -> ValidationResult:
        result = ValidationResult(
            rule_name=rule.name,
            field=rule.field,
            severity=rule.severity,
            value=value,
        )
        if value is None:
            return result  # Nulls don't violate uniqueness

        seen = self._seen_values.get(rule.field)
        if seen is None:
            seen = set()
            self._seen_values[rule.field] = seen

        hashable_value = str(value)
        if hashable_value in seen:
            result.valid = False
            result.message = rule.message or f"Duplicate value '{value}' for field '{rule.field}'"
        else:
            seen.add(hashable_value)
        return result

    def validate_batch(self, rows: list[dict[str, Any]]) -> BatchValidationResult:
        """Validate an entire batch of rows."""
        # Reset uniqueness tracking
        for field in self._seen_values:
            self._seen_values[field] = set()

        batch_result = BatchValidationResult(total_rows=len(rows))

        for idx, row in enumerate(rows):
            row_errors = self.validate_row(row)
            if not row_errors:
                batch_result.valid_rows += 1
                continue

            has_block = False
            has_warn = False
            for err in row_errors:
                batch_result.errors.append({
                    "row_index": idx,
                    "field": err.field,
                    "rule": err.rule_name,
                    "message": err.message,
                    "severity": err.severity.value,
                    "value": repr(err.value)[:100],
                })
                if err.severity == Severity.BLOCK:
                    has_block = True
                else:
                    has_warn = True

            if has_block:
                batch_result.blocked_rows += 1
            elif has_warn:
                batch_result.warning_rows += 1
                batch_result.valid_rows += 1  # Warnings still count as valid

        return batch_result


# ---------------------------------------------------------------------------
# Convenience function for pipeline step integration
# ---------------------------------------------------------------------------

def validate_value(value: Any, config: dict[str, Any], row: dict[str, Any] | None = None) -> None:
    """Validate a single value from a pipeline step config.

    Raises TransformationError if validation fails with BLOCK severity.
    """
    rules_config = config.get("rules", [])
    if not rules_config:
        # Single rule config
        rule = ValidationRule.model_validate(config)
        result = rule.validate_value(value, row)
        if not result.valid and result.severity == Severity.BLOCK:
            raise TransformationError(result.message)
        return

    for rule_cfg in rules_config:
        rule = ValidationRule.model_validate(rule_cfg)
        result = rule.validate_value(value, row)
        if not result.valid and result.severity == Severity.BLOCK:
            raise TransformationError(result.message)
