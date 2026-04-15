"""Data Sampler — flexible data sampling with multiple modes.

Sampling modes: first_n, random, stratified, error_rows, filtered.
Configurable sample size for preview and debugging purposes.

Usage:
    sampler = DataSampler(source_data)
    sample = await sampler.sample(mode="stratified", size=50, stratify_column="category")
"""

from __future__ import annotations

import hashlib
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

import structlog

logger = structlog.get_logger(__name__)


# ── Enums & Data Classes ──────────────────────────────────────────────────


class SamplingMode(str, Enum):
    FIRST_N = "first_n"
    RANDOM = "random"
    STRATIFIED = "stratified"
    ERROR_ROWS = "error_rows"
    FILTERED = "filtered"


@dataclass
class SampleResult:
    """Result of a sampling operation."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    total_source_rows: int = 0
    sampled_count: int = 0
    mode: str = "first_n"
    stratification_info: dict[str, int] | None = None
    filter_expression: str | None = None
    seed: int | None = None
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "rows": self.rows,
            "total_source_rows": self.total_source_rows,
            "sampled_count": self.sampled_count,
            "mode": self.mode,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }
        if self.stratification_info:
            result["stratification_info"] = self.stratification_info
        if self.filter_expression:
            result["filter_expression"] = self.filter_expression
        if self.seed is not None:
            result["seed"] = self.seed
        return result


# ── Data Sampler ──────────────────────────────────────────────────────────


class DataSampler:
    """Flexible data sampler with multiple sampling strategies."""

    def __init__(
        self,
        source_data: list[dict[str, Any]],
        *,
        error_row_indices: list[int] | None = None,
    ) -> None:
        self._data = source_data
        self._error_indices = set(error_row_indices or [])

    async def sample(
        self,
        mode: SamplingMode | str = SamplingMode.FIRST_N,
        size: int = 20,
        *,
        stratify_column: str | None = None,
        filter_expression: str | None = None,
        filter_fn: Callable[[dict[str, Any]], bool] | None = None,
        seed: int | None = None,
    ) -> SampleResult:
        """Sample data using the specified mode and size."""
        start = time.monotonic()

        if isinstance(mode, str):
            mode = SamplingMode(mode)

        result = SampleResult(
            total_source_rows=len(self._data),
            mode=mode.value,
            seed=seed,
        )

        if mode == SamplingMode.FIRST_N:
            rows = self._sample_first_n(size)
        elif mode == SamplingMode.RANDOM:
            rows = self._sample_random(size, seed)
        elif mode == SamplingMode.STRATIFIED:
            rows, strat_info = self._sample_stratified(
                size, stratify_column or ""
            )
            result.stratification_info = strat_info
        elif mode == SamplingMode.ERROR_ROWS:
            rows = self._sample_error_rows(size)
        elif mode == SamplingMode.FILTERED:
            rows = self._sample_filtered(
                size,
                filter_expression=filter_expression,
                filter_fn=filter_fn,
            )
            result.filter_expression = filter_expression
        else:
            rows = self._sample_first_n(size)

        result.rows = rows
        result.sampled_count = len(rows)
        result.processing_time_ms = (time.monotonic() - start) * 1000

        return result

    def _sample_first_n(self, size: int) -> list[dict[str, Any]]:
        """Return the first N rows."""
        return [
            {**row, "_row_index": idx}
            for idx, row in enumerate(self._data[:size])
        ]

    def _sample_random(
        self, size: int, seed: int | None = None
    ) -> list[dict[str, Any]]:
        """Return N randomly selected rows."""
        if seed is not None:
            rng = random.Random(seed)
        else:
            rng = random.Random()

        indices = list(range(len(self._data)))
        sample_size = min(size, len(indices))
        selected = rng.sample(indices, sample_size)

        return [
            {**self._data[idx], "_row_index": idx}
            for idx in sorted(selected)
        ]

    def _sample_stratified(
        self, size: int, column: str
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Return a proportionally stratified sample by column value."""
        if not column:
            return self._sample_first_n(size), {}

        # Group rows by column value
        groups: dict[str, list[int]] = {}
        for idx, row in enumerate(self._data):
            key = str(row.get(column, "__null__"))
            groups.setdefault(key, []).append(idx)

        # Calculate proportional allocation
        total = len(self._data)
        strat_info: dict[str, int] = {}
        selected_indices: list[int] = []

        for key, indices in groups.items():
            proportion = len(indices) / total if total > 0 else 0
            group_sample_size = max(1, round(size * proportion))
            sample = indices[:group_sample_size]
            selected_indices.extend(sample)
            strat_info[key] = len(sample)

        # Cap at requested size
        selected_indices = sorted(selected_indices[:size])

        rows = [
            {**self._data[idx], "_row_index": idx}
            for idx in selected_indices
        ]
        return rows, strat_info

    def _sample_error_rows(self, size: int) -> list[dict[str, Any]]:
        """Return rows that were flagged as errors."""
        if not self._error_indices:
            return []

        indices = sorted(self._error_indices)[:size]
        return [
            {**self._data[idx], "_row_index": idx}
            for idx in indices
            if idx < len(self._data)
        ]

    def _sample_filtered(
        self,
        size: int,
        *,
        filter_expression: str | None = None,
        filter_fn: Callable[[dict[str, Any]], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """Return rows matching a filter condition."""
        matched: list[dict[str, Any]] = []

        for idx, row in enumerate(self._data):
            if len(matched) >= size:
                break

            if filter_fn and filter_fn(row):
                matched.append({**row, "_row_index": idx})
            elif filter_expression:
                if self._evaluate_filter(row, filter_expression):
                    matched.append({**row, "_row_index": idx})

        return matched

    @staticmethod
    def _evaluate_filter(row: dict[str, Any], expression: str) -> bool:
        """Evaluate a simple filter expression against a row.

        Supported operators: ==, !=, >, <, >=, <=, contains, is_null, not_null
        Format: "column operator value"
        """
        parts = expression.strip().split(None, 2)
        if len(parts) < 2:
            return False

        column = parts[0]
        operator = parts[1]
        value = parts[2] if len(parts) > 2 else ""

        row_value = row.get(column)

        try:
            if operator == "is_null":
                return row_value is None
            elif operator == "not_null":
                return row_value is not None
            elif operator == "==":
                return str(row_value) == value
            elif operator == "!=":
                return str(row_value) != value
            elif operator == "contains":
                return value.lower() in str(row_value).lower()
            elif operator == ">":
                return float(row_value) > float(value) if row_value is not None else False
            elif operator == "<":
                return float(row_value) < float(value) if row_value is not None else False
            elif operator == ">=":
                return float(row_value) >= float(value) if row_value is not None else False
            elif operator == "<=":
                return float(row_value) <= float(value) if row_value is not None else False
        except (ValueError, TypeError):
            return False

        return False
