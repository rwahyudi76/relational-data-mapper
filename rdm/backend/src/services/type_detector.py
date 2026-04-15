"""Type detection engine.

Analyzes column values to detect data types with confidence scores
and column-level statistics.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from enum import Enum

import structlog

logger = structlog.get_logger(__name__)


class DetectedType(str, Enum):
    """Supported detected column types."""

    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    EMAIL = "email"
    PHONE = "phone"
    URL = "url"


@dataclass
class ColumnStats:
    """Statistics for a single column."""

    null_count: int = 0
    unique_count: int = 0
    total_count: int = 0
    min_value: Any = None
    max_value: Any = None
    sample_values: list[Any] = field(default_factory=list)


@dataclass
class ColumnTypeResult:
    """Type detection result for a single column."""

    column_name: str
    detected_type: DetectedType
    confidence: float  # 0.0 to 1.0
    stats: ColumnStats
    type_distribution: dict[str, float]  # type -> fraction of values matching


# ── Regex patterns for type detection ────────────────────────────────────

_EMAIL_RE = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)
_PHONE_RE = re.compile(
    r"^[\+]?[(]?[0-9]{1,4}[)]?[\s.\-]?[0-9]{1,4}[\s.\-]?[0-9]{1,9}$"
)
_URL_RE = re.compile(
    r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE
)
_DATE_PATTERNS = [
    r"^\d{4}-\d{2}-\d{2}$",                           # 2024-01-15
    r"^\d{2}/\d{2}/\d{4}$",                           # 01/15/2024
    r"^\d{2}-\d{2}-\d{4}$",                           # 15-01-2024
    r"^\d{1,2}\s+\w{3,9}\s+\d{4}$",                   # 15 January 2024
    r"^\w{3,9}\s+\d{1,2},?\s+\d{4}$",                 # January 15, 2024
]
_DATETIME_PATTERNS = [
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?",  # ISO 8601
    r"^\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}",             # MM/DD/YYYY HH:MM
]
_BOOLEAN_VALUES = {
    "true", "false", "yes", "no", "1", "0",
    "t", "f", "y", "n", "on", "off",
}

_DATE_RES = [re.compile(p) for p in _DATE_PATTERNS]
_DATETIME_RES = [re.compile(p) for p in _DATETIME_PATTERNS]


def _is_null(value: Any) -> bool:
    """Check if a value is null/empty."""
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip().lower()
        return stripped in ("", "null", "none", "n/a", "na", "-", "nan")
    return False


def _classify_value(value: Any) -> DetectedType:
    """Classify a single non-null value into a type."""
    if isinstance(value, bool):
        return DetectedType.BOOLEAN
    if isinstance(value, int):
        return DetectedType.INTEGER
    if isinstance(value, float):
        return DetectedType.FLOAT
    if isinstance(value, datetime):
        return DetectedType.DATETIME

    s = str(value).strip()

    # Boolean check
    if s.lower() in _BOOLEAN_VALUES:
        return DetectedType.BOOLEAN

    # Email check
    if _EMAIL_RE.match(s):
        return DetectedType.EMAIL

    # URL check
    if _URL_RE.match(s):
        return DetectedType.URL

    # Phone check (only if digits make up most of the string)
    digits_only = re.sub(r"[^\d]", "", s)
    if len(digits_only) >= 7 and _PHONE_RE.match(s):
        return DetectedType.PHONE

    # Datetime check (before date — datetime is more specific)
    for pattern in _DATETIME_RES:
        if pattern.match(s):
            return DetectedType.DATETIME

    # Date check
    for pattern in _DATE_RES:
        if pattern.match(s):
            return DetectedType.DATE

    # Integer check
    try:
        int(s)
        return DetectedType.INTEGER
    except (ValueError, OverflowError):
        pass

    # Float check
    try:
        float(s)
        return DetectedType.FLOAT
    except (ValueError, OverflowError):
        pass

    return DetectedType.STRING


def detect_column_type(
    column_name: str,
    values: list[Any],
    sample_size: int = 5,
) -> ColumnTypeResult:
    """Detect the type of a column from its values.

    Args:
        column_name: Name of the column.
        values: All values in the column.
        sample_size: Number of sample values to include in stats.

    Returns:
        ColumnTypeResult with detected type, confidence, and statistics.
    """
    total = len(values)
    if total == 0:
        return ColumnTypeResult(
            column_name=column_name,
            detected_type=DetectedType.STRING,
            confidence=0.0,
            stats=ColumnStats(),
            type_distribution={},
        )

    # Separate nulls from non-nulls
    non_null_values = [v for v in values if not _is_null(v)]
    null_count = total - len(non_null_values)

    if not non_null_values:
        return ColumnTypeResult(
            column_name=column_name,
            detected_type=DetectedType.STRING,
            confidence=0.0,
            stats=ColumnStats(null_count=null_count, total_count=total),
            type_distribution={},
        )

    # Classify each non-null value
    type_counts: Counter[DetectedType] = Counter()
    for v in non_null_values:
        detected = _classify_value(v)
        type_counts[detected] += 1

    # Determine winner
    most_common_type, most_common_count = type_counts.most_common(1)[0]
    confidence = most_common_count / len(non_null_values)

    # Build type distribution
    type_distribution = {
        t.value: count / len(non_null_values)
        for t, count in type_counts.items()
    }

    # Compute stats
    string_values = [str(v) for v in non_null_values]
    unique_count = len(set(string_values))

    # Min/max for numeric types
    min_val: Any = None
    max_val: Any = None
    if most_common_type in (DetectedType.INTEGER, DetectedType.FLOAT):
        numeric_vals = []
        for v in non_null_values:
            try:
                numeric_vals.append(float(str(v)))
            except (ValueError, TypeError):
                pass
        if numeric_vals:
            min_val = min(numeric_vals)
            max_val = max(numeric_vals)
            # Keep as int if integer type
            if most_common_type == DetectedType.INTEGER:
                min_val = int(min_val)
                max_val = int(max_val)
    else:
        # Lexicographic min/max for strings
        if string_values:
            min_val = min(string_values)
            max_val = max(string_values)

    # Sample values (first N non-null)
    sample_values = [v for v in non_null_values[:sample_size]]

    stats = ColumnStats(
        null_count=null_count,
        unique_count=unique_count,
        total_count=total,
        min_value=min_val,
        max_value=max_val,
        sample_values=sample_values,
    )

    return ColumnTypeResult(
        column_name=column_name,
        detected_type=most_common_type,
        confidence=round(confidence, 4),
        stats=stats,
        type_distribution=type_distribution,
    )


def detect_all_columns(
    headers: list[str],
    rows: list[list[Any]],
    sample_size: int = 5,
) -> list[ColumnTypeResult]:
    """Detect types for all columns in a dataset.

    Args:
        headers: Column names.
        rows: 2D list of row data.
        sample_size: Number of sample values per column.

    Returns:
        List of ColumnTypeResult, one per column.
    """
    results: list[ColumnTypeResult] = []

    for col_idx, header in enumerate(headers):
        col_values = [
            row[col_idx] if col_idx < len(row) else None
            for row in rows
        ]
        result = detect_column_type(header, col_values, sample_size=sample_size)
        results.append(result)

    logger.info(
        "type_detection_complete",
        columns=len(headers),
        rows=len(rows),
    )

    return results


def column_type_result_to_dict(result: ColumnTypeResult) -> dict[str, Any]:
    """Serialize a ColumnTypeResult to a JSON-safe dict."""
    return {
        "column_name": result.column_name,
        "detected_type": result.detected_type.value,
        "confidence": result.confidence,
        "stats": {
            "null_count": result.stats.null_count,
            "unique_count": result.stats.unique_count,
            "total_count": result.stats.total_count,
            "min_value": result.stats.min_value,
            "max_value": result.stats.max_value,
            "sample_values": result.stats.sample_values,
        },
        "type_distribution": result.type_distribution,
    }
