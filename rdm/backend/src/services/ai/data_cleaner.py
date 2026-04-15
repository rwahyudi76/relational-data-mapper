"""AI Data Cleaner — suggests and applies data cleaning operations.

Standardizes formats, fixes typos, normalizes values, and provides
one-click batch cleaning capabilities.

Usage:
    cleaner = DataCleaner(llm_client)
    result = await cleaner.suggest(source_data, columns=["name", "email"])
    cleaned = await cleaner.apply(source_data, operations=result.operations)
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


class LLMClient(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str: ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class CleaningOperation:
    """A single cleaning operation to apply to a column."""

    column: str
    operation: str  # "trim", "lowercase", "standardize_date", "fix_email", etc.
    config: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    affected_rows: int = 0
    before_sample: list[str] = field(default_factory=list)
    after_sample: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "operation": self.operation,
            "config": self.config,
            "description": self.description,
            "affected_rows": self.affected_rows,
            "before_sample": self.before_sample[:5],
            "after_sample": self.after_sample[:5],
        }


@dataclass
class CleaningSuggestion:
    """Aggregate cleaning suggestion result."""

    operations: list[CleaningOperation] = field(default_factory=list)
    total_affected_rows: int = 0
    total_columns_affected: int = 0
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "operations": [o.to_dict() for o in self.operations],
            "total_affected_rows": self.total_affected_rows,
            "total_columns_affected": self.total_columns_affected,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


@dataclass
class CleaningResult:
    """Result of applying cleaning operations."""

    cleaned_data: list[dict[str, Any]] = field(default_factory=list)
    operations_applied: int = 0
    rows_modified: int = 0
    cells_modified: int = 0
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "cleaned_data": self.cleaned_data,
            "operations_applied": self.operations_applied,
            "rows_modified": self.rows_modified,
            "cells_modified": self.cells_modified,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── Data Cleaner ──────────────────────────────────────────────────────────


class DataCleaner:
    """Suggests and applies data cleaning operations."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def suggest(
        self,
        source_data: list[dict[str, Any]],
        columns: list[str] | None = None,
    ) -> CleaningSuggestion:
        """Analyze data and suggest cleaning operations."""
        start = time.monotonic()
        result = CleaningSuggestion()

        if not source_data:
            return result

        target_cols = columns or list(source_data[0].keys())
        affected_columns: set[str] = set()

        for col in target_cols:
            values = [row.get(col) for row in source_data if col in row]
            ops = self._analyze_column_for_cleaning(col, values)

            if ops:
                result.operations.extend(ops)
                affected_columns.add(col)
                result.total_affected_rows += max(
                    (o.affected_rows for o in ops), default=0
                )

        result.total_columns_affected = len(affected_columns)

        # LLM enhancement
        if self._llm and source_data:
            try:
                extra_ops = await self._suggest_with_llm(source_data, target_cols)
                if extra_ops:
                    result.operations.extend(extra_ops)
            except Exception as exc:
                logger.debug("llm_cleaning_suggest_failed", error=str(exc))

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    async def apply(
        self,
        source_data: list[dict[str, Any]],
        operations: list[CleaningOperation] | list[dict[str, Any]],
    ) -> CleaningResult:
        """Apply cleaning operations to source data."""
        start = time.monotonic()
        result = CleaningResult()

        # Deep copy data
        cleaned = [dict(row) for row in source_data]
        modified_rows: set[int] = set()
        cells_modified = 0

        # Normalize operations
        ops: list[CleaningOperation] = []
        for op in operations:
            if isinstance(op, dict):
                ops.append(
                    CleaningOperation(
                        column=op.get("column", ""),
                        operation=op.get("operation", ""),
                        config=op.get("config", {}),
                    )
                )
            else:
                ops.append(op)

        for op in ops:
            for idx, row in enumerate(cleaned):
                if op.column not in row:
                    continue

                original = row[op.column]
                new_value = self._apply_operation(original, op)

                if new_value != original:
                    row[op.column] = new_value
                    modified_rows.add(idx)
                    cells_modified += 1

            result.operations_applied += 1

        result.cleaned_data = cleaned
        result.rows_modified = len(modified_rows)
        result.cells_modified = cells_modified
        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    def _analyze_column_for_cleaning(
        self, column: str, values: list[Any]
    ) -> list[CleaningOperation]:
        """Analyze a column and suggest cleaning operations."""
        ops: list[CleaningOperation] = []
        str_vals = [str(v) for v in values if v is not None]

        if not str_vals:
            return ops

        total = len(str_vals)

        # Trim whitespace
        trim_count = sum(1 for v in str_vals if v != v.strip())
        if trim_count > 0:
            affected = [v for v in str_vals if v != v.strip()]
            ops.append(
                CleaningOperation(
                    column=column,
                    operation="trim",
                    description=f"Trim whitespace from {trim_count} values",
                    affected_rows=trim_count,
                    before_sample=[repr(v) for v in affected[:5]],
                    after_sample=[v.strip() for v in affected[:5]],
                )
            )

        # Standardize empty strings to NULL
        empty_count = sum(1 for v in str_vals if v.strip() == "")
        if empty_count > 0:
            ops.append(
                CleaningOperation(
                    column=column,
                    operation="empty_to_null",
                    description=f"Convert {empty_count} empty strings to NULL",
                    affected_rows=empty_count,
                    before_sample=['""'],
                    after_sample=["NULL"],
                )
            )

        # Fix email format
        if self._is_email_column(column, str_vals):
            bad_emails = [v for v in str_vals if v and not self._is_valid_email(v)]
            if bad_emails:
                ops.append(
                    CleaningOperation(
                        column=column,
                        operation="fix_email",
                        description=f"Fix {len(bad_emails)} invalid email formats",
                        affected_rows=len(bad_emails),
                        before_sample=bad_emails[:5],
                        after_sample=[self._clean_email(e) for e in bad_emails[:5]],
                    )
                )

        # Standardize phone numbers
        if self._is_phone_column(column):
            inconsistent = [v for v in str_vals if v and re.search(r"\d", v)]
            if len(set(len(v) for v in inconsistent)) > 2:
                ops.append(
                    CleaningOperation(
                        column=column,
                        operation="standardize_phone",
                        description="Standardize phone number formats",
                        affected_rows=len(inconsistent),
                        config={"format": "E.164"},
                        before_sample=inconsistent[:5],
                    )
                )

        # Standardize casing for name-like columns
        if self._is_name_column(column):
            bad_case = [
                v for v in str_vals
                if v and v != v.strip().title() and not v.isupper()
            ]
            if bad_case and len(bad_case) > total * 0.1:
                ops.append(
                    CleaningOperation(
                        column=column,
                        operation="title_case",
                        description=f"Standardize {len(bad_case)} names to title case",
                        affected_rows=len(bad_case),
                        before_sample=bad_case[:5],
                        after_sample=[v.strip().title() for v in bad_case[:5]],
                    )
                )

        # Remove duplicate spaces
        multi_space = [v for v in str_vals if "  " in v]
        if multi_space:
            ops.append(
                CleaningOperation(
                    column=column,
                    operation="normalize_spaces",
                    description=f"Remove extra spaces from {len(multi_space)} values",
                    affected_rows=len(multi_space),
                    before_sample=multi_space[:5],
                    after_sample=[re.sub(r"\s+", " ", v).strip() for v in multi_space[:5]],
                )
            )

        return ops

    def _apply_operation(self, value: Any, op: CleaningOperation) -> Any:
        """Apply a single cleaning operation to a value."""
        if value is None:
            return value

        operation = op.operation
        str_val = str(value)

        if operation == "trim":
            return str_val.strip()
        elif operation == "empty_to_null":
            return None if str_val.strip() == "" else value
        elif operation == "lowercase":
            return str_val.lower()
        elif operation == "uppercase":
            return str_val.upper()
        elif operation == "title_case":
            return str_val.strip().title()
        elif operation == "normalize_spaces":
            return re.sub(r"\s+", " ", str_val).strip()
        elif operation == "fix_email":
            return self._clean_email(str_val)
        elif operation == "standardize_phone":
            return self._clean_phone(str_val)
        elif operation == "replace":
            old = op.config.get("old", "")
            new = op.config.get("new", "")
            return str_val.replace(old, new)
        elif operation == "regex_replace":
            pattern = op.config.get("pattern", "")
            replacement = op.config.get("replacement", "")
            return re.sub(pattern, replacement, str_val)
        elif operation == "truncate":
            max_len = op.config.get("max_length", 255)
            return str_val[:max_len]

        return value

    async def _suggest_with_llm(
        self,
        source_data: list[dict[str, Any]],
        columns: list[str],
    ) -> list[CleaningOperation]:
        """Use LLM to suggest additional cleaning operations."""
        assert self._llm is not None

        sample = json.dumps(source_data[:5], indent=2, default=str)

        prompt = f"""Analyze this sample data and suggest data cleaning operations.
Only suggest operations not already handled by standard rules (trim, case, format).

Columns: {json.dumps(columns)}
Sample data:
{sample}

Respond with JSON array:
[{{"column": "...", "operation": "...", "description": "...", "config": {{}}}}]

Focus on: typos, inconsistent formatting, domain-specific patterns.
"""
        response = await self._llm.complete(prompt, max_tokens=1000)

        try:
            text = response.strip()
            if "```" in text:
                text = text.split("```json")[-1].split("```")[0].strip()
            data = json.loads(text)
            return [
                CleaningOperation(
                    column=item.get("column", ""),
                    operation=item.get("operation", ""),
                    description=item.get("description", ""),
                    config=item.get("config", {}),
                )
                for item in data
                if isinstance(item, dict)
            ]
        except (json.JSONDecodeError, KeyError):
            return []

    @staticmethod
    def _is_email_column(column: str, values: list[str]) -> bool:
        col_lower = column.lower()
        if "email" in col_lower or "e_mail" in col_lower:
            return True
        at_count = sum(1 for v in values if "@" in v)
        return at_count > len(values) * 0.5

    @staticmethod
    def _is_valid_email(value: str) -> bool:
        return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value.strip()))

    @staticmethod
    def _clean_email(value: str) -> str:
        cleaned = value.strip().lower()
        cleaned = re.sub(r"\s+", "", cleaned)
        return cleaned

    @staticmethod
    def _is_phone_column(column: str) -> bool:
        return any(
            kw in column.lower()
            for kw in ("phone", "tel", "mobile", "fax", "cell")
        )

    @staticmethod
    def _clean_phone(value: str) -> str:
        digits = re.sub(r"[^\d+]", "", value)
        return digits

    @staticmethod
    def _is_name_column(column: str) -> bool:
        return any(
            kw in column.lower()
            for kw in ("name", "first_name", "last_name", "full_name", "company")
        )
