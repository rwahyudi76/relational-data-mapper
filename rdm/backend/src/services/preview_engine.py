"""Data Preview Engine — transforms source data without writing to DB.

Produces a side-by-side comparison of original vs transformed data,
with color-coding metadata indicating what changed, what used defaults,
and what errored.

Usage:
    engine = PreviewEngine(mapping, transformation_rules)
    result = await engine.preview(source_data, limit=20)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from src.models.mapping import Mapping
    from src.models.transformation import TransformationRule

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class CellStatus(StrEnum):
    """Status of a single cell after transformation."""

    UNCHANGED = "unchanged"
    TRANSFORMED = "transformed"
    DEFAULT_USED = "default_used"
    ERROR = "error"
    NULL_FILLED = "null_filled"
    TYPE_COERCED = "type_coerced"


@dataclass
class CellPreview:
    """Preview of a single cell transformation."""

    column: str
    original_value: Any
    transformed_value: Any
    status: CellStatus
    transformation_applied: str | None = None
    error_message: str | None = None


@dataclass
class RowPreview:
    """Side-by-side preview for a single row."""

    row_number: int
    cells: list[CellPreview] = field(default_factory=list)
    has_errors: bool = False
    has_defaults: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_number": self.row_number,
            "cells": [
                {
                    "column": c.column,
                    "original_value": c.original_value,
                    "transformed_value": c.transformed_value,
                    "status": c.status.value,
                    "transformation_applied": c.transformation_applied,
                    "error_message": c.error_message,
                }
                for c in self.cells
            ],
            "has_errors": self.has_errors,
            "has_defaults": self.has_defaults,
        }


@dataclass
class PreviewResult:
    """Aggregate preview result."""

    rows: list[RowPreview] = field(default_factory=list)
    total_rows_sampled: int = 0
    total_transformed: int = 0
    total_defaults_used: int = 0
    total_errors: int = 0
    processing_time_ms: float = 0.0
    column_summary: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows": [r.to_dict() for r in self.rows],
            "total_rows_sampled": self.total_rows_sampled,
            "total_transformed": self.total_transformed,
            "total_defaults_used": self.total_defaults_used,
            "total_errors": self.total_errors,
            "processing_time_ms": round(self.processing_time_ms, 2),
            "column_summary": self.column_summary,
        }


# ── Preview Engine ────────────────────────────────────────────────────────


class PreviewEngine:
    """Transforms source data using mapping config without any DB writes."""

    def __init__(
        self,
        mapping: Mapping,
        transformation_rules: list[TransformationRule] | None = None,
    ) -> None:
        self._mapping = mapping
        self._column_mappings: dict[str, Any] = mapping.column_mappings or {}
        self._rules = sorted(
            transformation_rules or [],
            key=lambda r: r.order,
        )

    async def preview(
        self,
        source_data: list[dict[str, Any]],
        limit: int = 20,
    ) -> PreviewResult:
        """Generate preview for the first N rows of source data."""
        start = time.monotonic()
        result = PreviewResult()

        rows = source_data[:limit]
        result.total_rows_sampled = len(rows)

        for idx, row in enumerate(rows):
            row_preview = self._preview_row(row, idx)
            result.rows.append(row_preview)

            for cell in row_preview.cells:
                # Update column summary
                col_stats = result.column_summary.setdefault(
                    cell.column,
                    {"transformed": 0, "default_used": 0, "error": 0, "unchanged": 0},
                )
                col_stats[cell.status.value] = col_stats.get(cell.status.value, 0) + 1

                # Update totals
                if cell.status == CellStatus.TRANSFORMED:
                    result.total_transformed += 1
                elif cell.status == CellStatus.DEFAULT_USED:
                    result.total_defaults_used += 1
                elif cell.status == CellStatus.ERROR:
                    result.total_errors += 1

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    def _preview_row(self, row: dict[str, Any], row_number: int) -> RowPreview:
        """Generate preview for a single row."""
        preview = RowPreview(row_number=row_number)

        for target_col, mapping_config in self._column_mappings.items():
            cell = self._preview_cell(row, target_col, mapping_config)
            preview.cells.append(cell)

            if cell.status == CellStatus.ERROR:
                preview.has_errors = True
            if cell.status == CellStatus.DEFAULT_USED:
                preview.has_defaults = True

        return preview

    def _preview_cell(
        self,
        row: dict[str, Any],
        target_col: str,
        mapping_config: Any,
    ) -> CellPreview:
        """Generate preview for a single cell."""
        source_col: str = ""
        default_value: Any = None

        if isinstance(mapping_config, str):
            source_col = mapping_config
        elif isinstance(mapping_config, dict):
            source_col = mapping_config.get("source_column", "")
            default_value = mapping_config.get("default_value")

        original = row.get(source_col)

        # Try transformation
        try:
            transformed = self._apply_transformations(target_col, original)

            if transformed is None and default_value is not None:
                return CellPreview(
                    column=target_col,
                    original_value=original,
                    transformed_value=default_value,
                    status=CellStatus.DEFAULT_USED,
                    transformation_applied="default_value",
                )

            if original is None and transformed is None:
                return CellPreview(
                    column=target_col,
                    original_value=original,
                    transformed_value=transformed,
                    status=CellStatus.NULL_FILLED if default_value else CellStatus.UNCHANGED,
                )

            if transformed != original:
                rule_name = self._get_applied_rule_name(target_col)
                return CellPreview(
                    column=target_col,
                    original_value=original,
                    transformed_value=transformed,
                    status=CellStatus.TRANSFORMED,
                    transformation_applied=rule_name,
                )

            return CellPreview(
                column=target_col,
                original_value=original,
                transformed_value=transformed,
                status=CellStatus.UNCHANGED,
            )

        except Exception as exc:
            return CellPreview(
                column=target_col,
                original_value=original,
                transformed_value=None,
                status=CellStatus.ERROR,
                error_message=str(exc),
            )

    def _apply_transformations(self, target_col: str, value: Any) -> Any:
        """Apply transformation rules to a value."""
        result = value
        for rule in self._rules:
            if hasattr(rule, "target_column") and rule.target_column == target_col:
                result = self._execute_rule(rule, result)
        return result

    def _execute_rule(self, rule: TransformationRule, value: Any) -> Any:
        """Execute a single transformation rule."""
        rule_config = rule.config if hasattr(rule, "config") else {}
        rule_type = rule.rule_type if hasattr(rule, "rule_type") else ""

        if rule_type == "uppercase":
            return str(value).upper() if value is not None else None
        elif rule_type == "lowercase":
            return str(value).lower() if value is not None else None
        elif rule_type == "trim":
            return str(value).strip() if value is not None else None
        elif rule_type == "replace":
            old = rule_config.get("old", "")
            new = rule_config.get("new", "")
            return str(value).replace(old, new) if value is not None else None
        elif rule_type == "cast_int":
            return int(value) if value is not None else None
        elif rule_type == "cast_float":
            return float(value) if value is not None else None
        elif rule_type == "default":
            return value if value is not None else rule_config.get("value")
        elif rule_type == "concatenate":
            prefix = rule_config.get("prefix", "")
            suffix = rule_config.get("suffix", "")
            return f"{prefix}{value}{suffix}" if value is not None else None
        elif rule_type == "truncate":
            max_len = rule_config.get("max_length", 255)
            return str(value)[:max_len] if value is not None else None

        # Unknown rule type — pass through
        return value

    def _get_applied_rule_name(self, target_col: str) -> str | None:
        """Get the name of the rule applied to a target column."""
        for rule in self._rules:
            if hasattr(rule, "target_column") and rule.target_column == target_col:
                return rule.rule_type if hasattr(rule, "rule_type") else "unknown"
        return None
